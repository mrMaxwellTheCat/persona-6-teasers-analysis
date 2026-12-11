"""Extracción NVDEC/NVENC, deduplicado CuPy, limpieza CuPy y mejora OpenCL."""

from __future__ import annotations

import hashlib
import subprocess
import tempfile
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from p6_pipeline.models import (
    CLEAN_RANGE_MAX,
    CLEAN_STD_MAX,
    COARSE_RATIO,
    DEFAULT_FINE,
    DEFAULT_QP,
    NLMEANS_P,
    NLMEANS_R,
    NLMEANS_S,
    SCHEMA_VERSION,
    TONEMAP_FILTER,
    UNSHARP_LA,
    UNSHARP_LX,
    UNSHARP_LY,
    WINDOW,
    MediaError,
)
from p6_pipeline.state import read_json, write_json_atomic
from p6_pipeline.trash import trash_paths

# ---------------------------------------------------------------- lógica pura (sin GPU)


def format_hms(seconds: float) -> str:
    """Formatea segundos como MM:SS o H:MM:SS si llega a una hora."""
    whole = max(0, round(seconds))
    h = whole // 3600
    m = (whole % 3600) // 60
    s = whole % 60
    if h > 0:
        return f"{h}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"


def format_filename_hms(seconds: float) -> str:
    """Formatea segundos para nombres de archivo ASCII (0h02m10s)."""
    whole = max(0, round(seconds))
    h = whole // 3600
    m = (whole % 3600) // 60
    s = whole % 60
    return f"{h}h{m:02d}m{s:02d}s"


def parse_packet_lines(stdout: str) -> list[tuple[float, bool]]:
    """Parsea la salida CSV de ffprobe packet=pts_time,flags."""
    packets: list[tuple[float, bool]] = []
    last_pts = 0.0
    for line in stdout.splitlines():
        raw = line.strip()
        if not raw:
            continue
        parts = raw.split(",")
        pts_raw = parts[0].strip() if len(parts) >= 1 else ""
        flags = parts[1].strip() if len(parts) >= 2 else ""
        try:
            pts = float(pts_raw)
        except ValueError:
            pts = last_pts
        last_pts = pts
        packets.append((pts, "K" in flags))
    return packets


def compute_source_timestamps(
    packets: list[tuple[float, bool]],
    section_start_seconds: float = 0.0,
) -> list[tuple[float, float, bool]]:
    """Devuelve (pts_seconds, source_timestamp_seconds, is_keyframe) por paquete."""
    if not packets:
        return []
    first_pts = packets[0][0]
    offset = section_start_seconds if (section_start_seconds > 5.0 and first_pts < 5.0) else 0.0
    return [(pts, pts + offset, is_key) for pts, is_key in packets]


def plan_dedup_groups(
    metrics: list[list[tuple[float, float]]],
    fine: float = DEFAULT_FINE,
    coarse_ratio: float = COARSE_RATIO,
) -> list[list[int]]:
    """Agrupa índices consecutivos según distancias fina (16 px) y gruesa (240 px)."""
    groups: list[list[int]] = []
    for j in range(len(metrics)):
        first = groups[-1][0] if groups else None
        if first is not None and j - first <= len(metrics[first]):
            fine_d, coarse_d = metrics[first][j - first - 1]
        else:
            fine_d = coarse_d = float("inf")
        if fine_d <= fine and coarse_d <= fine * coarse_ratio:
            groups[-1].append(j)
        else:
            groups.append([j])
    return groups


def is_blank_or_fade(
    y_std: float,
    content_range: float,
    mean_luma: float,
    std_max: float = CLEAN_STD_MAX,
    range_max: float = CLEAN_RANGE_MAX,
) -> str | None:
    """Clasifica un fotograma sin contenido útil como 'cleaned_blank', 'cleaned_fade' o None."""
    if y_std < std_max and content_range < range_max:
        if mean_luma < 25.0 or mean_luma > 230.0:
            return "cleaned_blank"
        return "cleaned_fade"
    return None


# ---------------------------------------------------------------- helpers ffmpeg / GPU


def _color_tags(is_hdr10: bool) -> list[str]:
    return [
        "-color_range",
        "pc" if is_hdr10 else "tv",
        "-colorspace",
        "bt709",
        "-color_trc",
        "bt709",
        "-color_primaries",
        "bt709",
    ]


def _decode_cmd(video_path: Path, codec_name: str, is_hdr10: bool) -> list[str]:
    return [
        "ffmpeg",
        "-hide_banner",
        "-v",
        "error",
        *(["-init_hw_device", "opencl=ocl:0.0", "-filter_hw_device", "ocl"] if is_hdr10 else []),
        "-hwaccel",
        "cuda",
        *(["-c:v", "av1"] if codec_name == "av1" else []),
        "-i",
        str(video_path),
        "-map",
        "0:v:0",
        "-vf",
        TONEMAP_FILTER if is_hdr10 else "format=nv12",
        "-fps_mode",
        "passthrough",
    ]


def _encode_avif_args(qp: int, is_hdr10: bool) -> list[str]:
    return [
        "-c:v",
        "av1_nvenc",
        "-preset",
        "p7",
        "-tune",
        "hq",
        "-rc",
        "constqp",
        "-qp",
        str(qp),
        "-g",
        "2",
        "-bf",
        "0",
        "-force_key_frames",
        "expr:1",
        "-forced-idr",
        "1",
        *_color_tags(is_hdr10),
        "-f",
        "segment",
        "-segment_format",
        "avif",
        "-segment_time",
        "0.0001",
        "-reset_timestamps",
        "1",
        "-segment_start_number",
        "1",
    ]


def _probe_packets(video_path: Path) -> list[tuple[float, bool]]:
    res = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "packet=pts_time,flags",
            "-of",
            "csv=p=0",
            str(video_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise MediaError(f"ffprobe packet probe falló: {res.stderr.strip()}")
    return parse_packet_lines(res.stdout)


def extract_frames(
    video_path: Path,
    download_meta: dict[str, Any],
    source_dir: Path,
    event_slug: str,
    qp: int = DEFAULT_QP,
    on_progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Extrae todos los fotogramas como AVIF en raw/ y genera frames_manifest.json."""
    packets = _probe_packets(video_path)
    if not packets:
        raise MediaError(f"No se encontraron paquetes de vídeo en {video_path.name}.")

    section_start = float(download_meta.get("section_start_seconds") or 0.0)
    stamped = compute_source_timestamps(packets, section_start_seconds=section_start)
    total = len(stamped)

    raw_dir = source_dir / "raw"
    staging = raw_dir / ".staging"
    staging.mkdir(parents=True, exist_ok=True)
    for old in staging.glob("*.avif"):
        trash_paths([old])

    codec = str(download_meta.get("codec_name") or "")
    is_hdr10 = bool(download_meta.get("is_hdr10"))
    cmd = [
        *_decode_cmd(video_path, codec, is_hdr10),
        *_encode_avif_args(qp, is_hdr10),
        "-progress",
        "pipe:1",
        "-nostats",
        str(staging / "%06d.avif"),
    ]

    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as ff:
        assert ff.stdout is not None
        for line in ff.stdout:
            if line.startswith("frame="):
                try:
                    done = int(line[6:].strip())
                except ValueError:
                    continue
                if on_progress is not None:
                    on_progress(done, total)
        stderr_out = ff.stderr.read() if ff.stderr else ""
        rc = ff.wait()

    if rc != 0:
        raise MediaError(f"ffmpeg extract falló con código {rc}: {stderr_out.strip()}")

    produced = sorted(staging.glob("[0-9]" * 6 + ".avif"))
    if not produced:
        raise MediaError("ffmpeg no produjo ningún fotograma AVIF.")

    raw_dir.mkdir(parents=True, exist_ok=True)
    for item in produced:
        item.rename(raw_dir / item.name)
    try:
        staging.rmdir()
    except OSError:
        pass

    count = len(produced)
    entries: list[dict[str, Any]] = []
    for idx in range(count):
        pts, src_ts, is_key = stamped[idx] if idx < len(stamped) else (0.0, section_start, False)
        frame_num = idx + 1
        entries.append(
            {
                "frame_id": f"{frame_num:06d}",
                "frame_number": frame_num,
                "pts_seconds": round(pts, 6),
                "source_timestamp_seconds": round(src_ts, 6),
                "source_timestamp_hms": format_hms(src_ts),
                "is_keyframe": is_key,
                "disposition": "kept",
                "merged_from": [],
                "clean_metrics": None,
                "enhanced": False,
            }
        )

    manifest = {
        "schema_version": SCHEMA_VERSION,
        "event_slug": event_slug,
        "source_key": download_meta["source_key"],
        "video_title": download_meta.get("title") or download_meta["source_key"],
        "section_start_seconds": section_start,
        "frames": entries,
    }
    write_json_atomic(source_dir / "frames_manifest.json", manifest)
    return manifest


def _stream_nv12_gpu(video_path: Path, codec: str, is_hdr10: bool, w: int, h: int):
    import cupy as cp
    import numpy as np

    ysize = w * h
    cw, ch = (w + 1) // 2 * 2, (h + 1) // 2
    buf_size = ysize + cw * ch
    with subprocess.Popen(
        [*_decode_cmd(video_path, codec, is_hdr10), "-f", "rawvideo", "-"],
        stdout=subprocess.PIPE,
    ) as ff:
        assert ff.stdout is not None
        buf = np.empty(buf_size, np.uint8)
        n = 0
        while got := ff.stdout.readinto(buf):
            n += 1
            if got != buf.size:
                raise MediaError(f"Fotograma {n} cortado: {got} de {buf.size} bytes.")
            yield n, cp.asarray(buf)
        ff.stdout.close()
        rc = ff.wait()
    if rc != 0:
        raise MediaError(f"ffmpeg rawvideo terminó con código {rc}")


def dedup_frames(
    video_path: Path,
    download_meta: dict[str, Any],
    source_dir: Path,
    qp: int = DEFAULT_QP,
    fine: float = DEFAULT_FINE,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[int, int]:
    """Elimina duplicados exactos (blake2b) y casi iguales en GPU (CuPy), conservando I-frames."""
    import cupy as cp

    manifest_path = source_dir / "frames_manifest.json"
    manifest = read_json(manifest_path)
    if manifest is None:
        raise MediaError("Falta frames_manifest.json antes de deduplicar.")

    raw_dir = source_dir / "raw"
    plan_path = source_dir / "dedup_plan.json"
    by_id = {entry["frame_id"]: entry for entry in manifest["frames"]}

    # Si existe dedup_plan.json de una ejecución interrumpida en medio del trash, reanudar aplicación
    existing_plan = read_json(plan_path)
    if existing_plan is not None:
        to_trash = [raw_dir / f"{fid}.avif" for fid in existing_plan.get("trash_ids", [])]
        trash_paths(to_trash)
        for fid, disp in existing_plan.get("dispositions", {}).items():
            if fid in by_id:
                by_id[fid]["disposition"] = disp
        for fid, merged in existing_plan.get("merged_from", {}).items():
            if fid in by_id:
                by_id[fid]["merged_from"] = merged
        write_json_atomic(manifest_path, manifest)
        kept = sum(1 for e in manifest["frames"] if e["disposition"] == "kept")
        return len(manifest["frames"]), kept

    frames = sorted(raw_dir.glob("[0-9]" * 6 + ".avif"))
    total_frames = len(frames)
    if total_frames == 0:
        return 0, 0

    def is_key(path: Path) -> bool:
        entry = by_id.get(path.stem)
        return bool(entry and entry.get("is_keyframe"))

    # 1. Duplicados exactos
    by_hash: dict[bytes, list[Path]] = {}
    for f in frames:
        by_hash.setdefault(hashlib.blake2b(f.read_bytes()).digest(), []).append(f)

    exact_dups: list[Path] = []
    for group in by_hash.values():
        keep = next((f for f in group if is_key(f)), group[0])
        exact_dups.extend(f for f in group if f is not keep)
    exact_set = set(exact_dups)
    survivors = [f for f in frames if f not in exact_set]

    # 2. Distancias en GPU (CuPy)
    w = int(download_meta["width"])
    h = int(download_meta["height"])
    ysize = w * h
    cw, ch = (w + 1) // 2 * 2, (h + 1) // 2
    codec = str(download_meta.get("codec_name") or "")
    is_hdr10 = bool(download_meta.get("is_hdr10"))

    def block_max(diff, block: int):
        hb, wb = diff.shape[0] // block, diff.shape[1] // block
        return diff[: hb * block, : wb * block].reshape(hb, block, wb, block).mean((1, 3)).max()

    def distances(a, b) -> tuple[float, float]:
        diff = cp.abs(a.astype(cp.float32) - b.astype(cp.float32))
        luma = diff[:ysize].reshape(h, w)
        chroma = diff[ysize:].reshape(ch, cw // 2, 2)

        def worst(block: int) -> float:
            return float(
                max(
                    block_max(luma, block),
                    block_max(chroma[..., 0], block // 2),
                    block_max(chroma[..., 1], block // 2),
                )
            )

        return worst(16), worst(240)

    index = {int(f.stem): i for i, f in enumerate(survivors)}
    metrics: list[list[tuple[float, float]]] = [[] for _ in survivors]
    window: deque[tuple[int, Any]] = deque(maxlen=WINDOW)
    total_video_frames = len(manifest["frames"])

    for n, img in _stream_nv12_gpu(video_path, codec, is_hdr10, w, h):
        j = index.get(n)
        if j is not None:
            for i, prev in window:
                metrics[i].append(distances(prev, img))
            window.append((j, img))
        if on_progress is not None:
            on_progress(n, total_video_frames)

    groups = plan_dedup_groups(metrics, fine=fine, coarse_ratio=COARSE_RATIO)
    averaged = [g for g in groups if len(g) > 1 and not any(is_key(survivors[j]) for j in g)]
    to_average = {j: g for g in averaged for j in g}

    made: list[Path] = []
    avg_tmp: Path | None = None
    if averaged:
        avg_tmp = Path(tempfile.mkdtemp(prefix=".avg_", dir=raw_dir))
        enc = subprocess.Popen(
            [
                "ffmpeg",
                "-hide_banner",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pix_fmt",
                "nv12",
                "-s",
                f"{w}x{h}",
                "-r",
                "60",
                "-i",
                "-",
                *_encode_avif_args(qp, is_hdr10),
                str(avg_tmp / "%06d.avif"),
            ],
            stdin=subprocess.PIPE,
        )
        assert enc.stdin is not None
        acc = None
        for n, img in _stream_nv12_gpu(video_path, codec, is_hdr10, w, h):
            j = index.get(n)
            if j is None or (g := to_average.get(j)) is None:
                continue
            acc = img.astype(cp.float32) if j == g[0] else acc + img
            if j == g[-1]:
                enc.stdin.write(cp.rint(acc / len(g)).astype(cp.uint8).get().tobytes())
        enc.stdin.close()
        if enc.wait() != 0:
            raise MediaError(f"ffmpeg promedios terminó con código {enc.returncode}")
        made = sorted(avg_tmp.glob("*.avif"))
        if len(made) != len(averaged):
            raise MediaError(f"Salieron {len(made)} promedios de {len(averaged)}.")

    # Construir plan persistido antes de tocar raw/
    trash_list: list[Path] = list(exact_dups)
    dispositions: dict[str, str] = {f.stem: "exact_dup" for f in exact_dups}
    merged_from_map: dict[str, list[str]] = {}
    rename_pairs: list[tuple[Path, Path]] = []
    avg_iter = iter(made)

    for g in groups:
        if len(g) <= 1:
            continue
        files = [survivors[j] for j in g]
        keep = next((f for f in files if is_key(f)), None)
        if keep is not None:
            for f in files:
                if f != keep:
                    trash_list.append(f)
                    dispositions[f.stem] = "near_dup_iframe"
        else:
            target = files[0]
            for f in files:
                trash_list.append(f)
                if f != target:
                    dispositions[f.stem] = "near_dup_merged"
            merged_from_map[target.stem] = [f.stem for f in files]
            rename_pairs.append((next(avg_iter), target))

    write_json_atomic(
        plan_path,
        {
            "trash_ids": [f.stem for f in trash_list],
            "dispositions": dispositions,
            "merged_from": merged_from_map,
        },
    )

    trash_paths(trash_list)
    for src_avg, dst in rename_pairs:
        src_avg.rename(dst)
    if avg_tmp is not None:
        try:
            avg_tmp.rmdir()
        except OSError:
            pass

    for fid, disp in dispositions.items():
        if fid in by_id:
            by_id[fid]["disposition"] = disp
    for fid, merged in merged_from_map.items():
        if fid in by_id:
            by_id[fid]["merged_from"] = merged
    write_json_atomic(manifest_path, manifest)

    kept_count = sum(1 for e in manifest["frames"] if e["disposition"] == "kept")
    return total_frames, kept_count


def clean_frames(
    download_meta: dict[str, Any],
    source_dir: Path,
    on_progress: Callable[[int, int], None] | None = None,
) -> tuple[int, int]:
    """Descarta en GPU (CuPy) fotogramas negros, blancos o de fundido uniforme a gio trash."""
    import cupy as cp
    import numpy as np

    manifest_path = source_dir / "frames_manifest.json"
    manifest = read_json(manifest_path)
    if manifest is None:
        raise MediaError("Falta frames_manifest.json antes de limpiar.")

    raw_dir = source_dir / "raw"
    by_id = {entry["frame_id"]: entry for entry in manifest["frames"]}
    kept_entries = [e for e in manifest["frames"] if e["disposition"] == "kept"]
    files = [raw_dir / f"{e['frame_id']}.avif" for e in kept_entries if (raw_dir / f"{e['frame_id']}.avif").is_file()]
    if not files:
        return 0, 0

    w = int(download_meta["width"])
    h = int(download_meta["height"])
    ysize = w * h
    cw, ch = (w + 1) // 2 * 2, (h + 1) // 2
    buf_size = ysize + cw * ch

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as lst:
        for f in files:
            safe = str(f.resolve()).replace("'", "'\\''")
            lst.write(f"file '{safe}'\n")
        list_path = Path(lst.name)

    to_trash: list[Path] = []
    try:
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-vf",
            # concat da marcas de tiempo repetidas a los AVIF sueltos: renumerarlas 0..N-1.
            "setpts=N/TB,format=nv12",
            "-fps_mode",
            "passthrough",
            "-f",
            "rawvideo",
            "-",
        ]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE) as ff:
            assert ff.stdout is not None
            buf = np.empty(buf_size, np.uint8)
            for idx, f in enumerate(files, 1):
                got = ff.stdout.readinto(buf)
                if got != buf.size:
                    raise MediaError(f"Error decodificando {f.name} en limpieza ({got}/{buf.size}).")
                arr = cp.asarray(buf, dtype=cp.float32)
                luma = arr[:ysize].reshape(h, w)
                chroma = arr[ysize:].reshape(ch, cw // 2, 2)

                y_std = float(luma.std())
                mean_luma = float(luma.mean())

                hb, wb = h // 8, w // 8
                y_blocks = luma[: hb * 8, : wb * 8].reshape(hb, 8, wb, 8).mean((1, 3))
                y_range = float(y_blocks.max() - y_blocks.min())

                chb, cwb = ch // 4, (cw // 2) // 4
                u_blocks = chroma[: chb * 4, : cwb * 4, 0].reshape(chb, 4, cwb, 4).mean((1, 3))
                v_blocks = chroma[: chb * 4, : cwb * 4, 1].reshape(chb, 4, cwb, 4).mean((1, 3))
                u_range = float(u_blocks.max() - u_blocks.min())
                v_range = float(v_blocks.max() - v_blocks.min())
                content_range = max(y_range, u_range, v_range)

                entry = by_id[f.stem]
                entry["clean_metrics"] = {
                    "y_std": round(y_std, 3),
                    "content_range": round(content_range, 3),
                }
                verdict = is_blank_or_fade(y_std, content_range, mean_luma)
                if verdict is not None:
                    entry["disposition"] = verdict
                    to_trash.append(f)

                if on_progress is not None:
                    on_progress(idx, len(files))
            ff.stdout.close()
            rc = ff.wait()
        if rc != 0:
            raise MediaError(f"ffmpeg limpieza terminó con código {rc}")
    finally:
        list_path.unlink(missing_ok=True)

    trash_paths(to_trash)
    write_json_atomic(manifest_path, manifest)
    remaining = len(files) - len(to_trash)
    return len(files), remaining


def enhance_frames(
    download_meta: dict[str, Any],
    source_dir: Path,
    qp: int = DEFAULT_QP,
    on_progress: Callable[[int, int], None] | None = None,
) -> int:
    """Mejora en GPU OpenCL (nlmeans_opencl + unsharp_opencl) en una sola pasada a prepared/."""
    manifest_path = source_dir / "frames_manifest.json"
    manifest = read_json(manifest_path)
    if manifest is None:
        raise MediaError("Falta frames_manifest.json antes de mejorar.")

    raw_dir = source_dir / "raw"
    prepared_dir = source_dir / "prepared"
    staging = prepared_dir / ".staging"
    staging.mkdir(parents=True, exist_ok=True)

    kept_entries = [e for e in manifest["frames"] if e["disposition"] == "kept"]
    files = [raw_dir / f"{e['frame_id']}.avif" for e in kept_entries if (raw_dir / f"{e['frame_id']}.avif").is_file()]
    if not files:
        return 0

    is_hdr10 = bool(download_meta.get("is_hdr10"))
    vf = (
        # Sin marcas únicas, el muxer segment junta varios fotogramas en un mismo .avif.
        f"setpts=N/TB,format=yuv420p,hwupload,"
        f"nlmeans_opencl=s={NLMEANS_S}:p={NLMEANS_P}:r={NLMEANS_R},"
        f"unsharp_opencl=lx={UNSHARP_LX}:ly={UNSHARP_LY}:la={UNSHARP_LA}:ca=0,"
        f"hwdownload,format=yuv420p,format=nv12"
    )

    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as lst:
        for f in files:
            safe = str(f.resolve()).replace("'", "'\\''")
            lst.write(f"file '{safe}'\n")
        list_path = Path(lst.name)

    try:
        cmd = [
            "ffmpeg",
            "-hide_banner",
            "-v",
            "error",
            "-init_hw_device",
            "opencl=ocl:0.0",
            "-filter_hw_device",
            "ocl",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(list_path),
            "-vf",
            vf,
            "-fps_mode",
            "passthrough",
            *_encode_avif_args(qp, is_hdr10),
            "-progress",
            "pipe:1",
            "-nostats",
            str(staging / "%06d.avif"),
        ]
        with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as ff:
            assert ff.stdout is not None
            for line in ff.stdout:
                if line.startswith("frame="):
                    try:
                        done = int(line[6:].strip())
                    except ValueError:
                        continue
                    if on_progress is not None:
                        on_progress(done, len(files))
            stderr_out = ff.stderr.read() if ff.stderr else ""
            rc = ff.wait()
        if rc != 0:
            raise MediaError(f"ffmpeg mejora OpenCL falló con código {rc}: {stderr_out.strip()}")
    finally:
        list_path.unlink(missing_ok=True)

    produced = sorted(staging.glob("[0-9]" * 6 + ".avif"))
    if len(produced) != len(files):
        raise MediaError(
            f"La mejora produjo {len(produced)} fotogramas de {len(files)} esperados."
        )

    by_id = {entry["frame_id"]: entry for entry in manifest["frames"]}
    for out_file, orig_file in zip(produced, files, strict=True):
        out_file.rename(prepared_dir / orig_file.name)
        by_id[orig_file.stem]["enhanced"] = True
    try:
        staging.rmdir()
    except OSError:
        pass

    write_json_atomic(manifest_path, manifest)
    return len(files)
