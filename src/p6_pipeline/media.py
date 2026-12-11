"""Descarga con yt-dlp, sondeo ffprobe, rechazo HLG y cálculo de bitrate efectivo."""

from __future__ import annotations

import json
import os
import re
import subprocess
from collections.abc import Callable
from fractions import Fraction
from pathlib import Path
from typing import Any

from p6_pipeline.models import SCHEMA_VERSION, MediaError, SourceSpec
from p6_pipeline.state import utc_now_iso, write_json_atomic
from p6_pipeline.trash import trash_paths

DOWNLOAD_PCT_RE = re.compile(r"\[download\]\s+(\d+(?:\.\d+)?)%")


def parse_fps(raw_fps: str | None) -> float:
    """Convierte r_frame_rate de ffprobe ('60000/1001' o '60') a float."""
    if not raw_fps:
        return 0.0
    try:
        return float(Fraction(raw_fps))
    except (ValueError, ZeroDivisionError):
        return 0.0


def compute_effective_bitrate(
    ytdlp_meta: dict[str, Any],
    ffprobe_stream: dict[str, Any],
    ffprobe_format: dict[str, Any],
) -> tuple[int, str]:
    """Calcula el bitrate efectivo de vídeo en bps con orden de prioridad determinista."""
    vbr_kbps = ytdlp_meta.get("vbr")
    if isinstance(vbr_kbps, (int, float)) and vbr_kbps > 0:
        return round(float(vbr_kbps) * 1000.0), "ytdlp_vbr"

    stream_br = ffprobe_stream.get("bit_rate")
    if stream_br is not None:
        try:
            val = int(float(stream_br))
            if val > 0:
                return val, "stream_bit_rate"
        except (TypeError, ValueError):
            pass

    tags = ffprobe_stream.get("tags") or {}
    for key in ("BPS", "BPS-eng", "bps"):
        if key in tags:
            try:
                val = int(float(tags[key]))
                if val > 0:
                    return val, "stream_bps_tag"
            except (TypeError, ValueError):
                pass

    fmt_br = ffprobe_format.get("bit_rate")
    if fmt_br is not None:
        try:
            total_bps = int(float(fmt_br))
            abr_kbps = ytdlp_meta.get("abr")
            abr_bps = round(float(abr_kbps) * 1000.0) if isinstance(abr_kbps, (int, float)) and abr_kbps > 0 else 0
            if total_bps > 0:
                return max(total_bps - abr_bps, 1), "format_minus_audio"
        except (TypeError, ValueError):
            pass

    return 0, "unknown"


def probe_remote(url: str) -> dict[str, Any]:
    """Consulta metadatos remotos sin descargar el vídeo."""
    cmd = ["yt-dlp", "-f", "bv*+ba/b", "--dump-single-json", "--no-playlist", url]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        err = (res.stderr or res.stdout).strip().splitlines()
        msg = err[-1] if err else f"yt-dlp terminó con código {res.returncode}"
        raise MediaError(f"No se pudo consultar la URL: {msg}")
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError as exc:
        raise MediaError(f"Respuesta JSON no válida de yt-dlp: {exc}") from exc


def probe_local_video(video_path: Path) -> tuple[dict[str, Any], dict[str, Any]]:
    """Extrae stream de vídeo y metadatos de formato con ffprobe."""
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-select_streams",
        "v:0",
        "-show_entries",
        (
            "stream=codec_name,width,height,pix_fmt,color_transfer,bit_rate,r_frame_rate"
            ":format=duration,bit_rate:stream_tags=BPS,BPS-eng"
        ),
        "-of",
        "json",
        str(video_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise MediaError(f"ffprobe falló en {video_path.name}: {res.stderr.strip()}")
    data = json.loads(res.stdout)
    streams = data.get("streams") or []
    if not streams:
        raise MediaError(f"El archivo {video_path.name} no contiene pista de vídeo.")
    return streams[0], data.get("format") or {}


def _format_ytdlp_section(start_seconds: float | None, end_seconds: float | None) -> str:
    start_str = "0" if start_seconds is None else f"{start_seconds:g}"
    end_str = "inf" if end_seconds is None else f"{end_seconds:g}"
    return f"*{start_str}-{end_str}"


def download_source(
    source: SourceSpec,
    video_dir: Path,
    repo_root: Path,
    on_progress: Callable[[float, float], None] | None = None,
) -> dict[str, Any]:
    """Descarga un vídeo o tramo en video/sources/<source_key>/ y guarda download.json."""
    meta = probe_remote(source.url)
    duration = float(meta.get("duration") or 0.0)
    if duration > 0:
        if source.start_seconds is not None and source.start_seconds >= duration:
            raise MediaError(
                f"El inicio ({source.start_raw}) supera la duración del vídeo ({duration:.1f} s)."
            )
        if source.end_seconds is not None and source.end_seconds > duration + 1.0:
            raise MediaError(
                f"El final ({source.end_raw}) supera la duración del vídeo ({duration:.1f} s)."
            )

    staging = video_dir / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    stale_staging = [child for child in staging.iterdir() if child.is_file()]
    if stale_staging:
        trash_paths(stale_staging)

    out_template = str(staging / "video.%(ext)s")
    cmd = [
        "yt-dlp",
        "-f",
        "bv*+ba/b",
        "--merge-output-format",
        "mkv",
        "--no-playlist",
        "--newline",
        "-o",
        out_template,
    ]
    if source.start_seconds is not None or source.end_seconds is not None:
        cmd += [
            "--download-sections",
            _format_ytdlp_section(source.start_seconds, source.end_seconds),
        ]
    cmd.append(source.url)

    stderr_lines: list[str] = []
    with subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    ) as proc:
        assert proc.stdout is not None
        for line in proc.stdout:
            m = DOWNLOAD_PCT_RE.search(line)
            if m and on_progress is not None:
                on_progress(float(m.group(1)), 100.0)
            elif "ERROR:" in line:
                stderr_lines.append(line.strip())
        rc = proc.wait()

    if rc != 0:
        detail = stderr_lines[-1] if stderr_lines else f"yt-dlp terminó con código {rc}"
        raise MediaError(f"Fallo al descargar: {detail}")

    candidates = sorted(staging.glob("video.*"))
    mkv_candidates = [p for p in candidates if p.suffix.lower() == ".mkv"]
    chosen = mkv_candidates[0] if mkv_candidates else (candidates[0] if candidates else None)
    if chosen is None or not chosen.is_file():
        raise MediaError("yt-dlp terminó sin producir archivo de vídeo.")

    final_video = video_dir / "video.mkv"
    os.replace(chosen, final_video)
    leftovers = [child for child in staging.iterdir() if child.is_file()]
    if leftovers:
        trash_paths(leftovers)
    try:
        staging.rmdir()
    except OSError:
        pass

    stream, fmt = probe_local_video(final_video)
    transfer = str(stream.get("color_transfer") or "bt709")
    if transfer == "arib-std-b67":
        raise MediaError("Vídeo HDR HLG: solo se admite SDR y HDR10 (PQ).")

    bitrate_bps, bitrate_source = compute_effective_bitrate(meta, stream, fmt)
    rel_video = str(final_video.relative_to(repo_root))

    download_record: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "source_key": source.source_key,
        "url": source.url,
        "video_id": str(meta.get("id") or source.video_key),
        "title": str(meta.get("title") or source.source_key),
        "uploader": meta.get("uploader"),
        "video_path": rel_video,
        "full_duration_seconds": duration,
        "clip_duration_seconds": float(fmt.get("duration") or duration),
        "section_start_seconds": float(source.start_seconds or 0.0),
        "section_end_seconds": source.end_seconds,
        "codec_name": str(stream.get("codec_name") or ""),
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "pix_fmt": str(stream.get("pix_fmt") or ""),
        "color_transfer": transfer,
        "is_hdr10": transfer == "smpte2084",
        "fps": parse_fps(stream.get("r_frame_rate")),
        "video_bitrate_bps": bitrate_bps,
        "bitrate_source": bitrate_source,
        "downloaded_at": utc_now_iso(),
    }
    write_json_atomic(video_dir / "download.json", download_record)
    return download_record
