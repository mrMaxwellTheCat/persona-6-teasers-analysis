"""Huella visual GPU 1 fps y deduplicado de vídeos repetidos dentro de un evento."""

from __future__ import annotations

import base64
import math
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from p6_pipeline.models import SCHEMA_VERSION, MediaError
from p6_pipeline.state import write_json_atomic

FP_WIDTH = 32
FP_HEIGHT = 18
FP_LUMA_SIZE = FP_WIDTH * FP_HEIGHT
FP_NV12_SIZE = FP_LUMA_SIZE * 3 // 2
FP_ACTIVE_STD_MIN = 3.0


def _frame_stats(pixels: bytes) -> tuple[float, float]:
    n = len(pixels)
    mean = sum(pixels) / n
    var = sum((p - mean) ** 2 for p in pixels) / n
    return mean, math.sqrt(var)


def build_fingerprint_record(
    source_key: str,
    luma_frames: list[bytes],
    width: int = FP_WIDTH,
    height: int = FP_HEIGHT,
) -> dict[str, Any]:
    """Construye el registro fingerprint.json a partir de planos de luma 32x18."""
    active_mask = [_frame_stats(frame)[1] >= FP_ACTIVE_STD_MIN for frame in luma_frames]
    raw = b"".join(luma_frames)
    return {
        "schema_version": SCHEMA_VERSION,
        "source_key": source_key,
        "sample_fps": 1.0,
        "width": width,
        "height": height,
        "frame_count": len(luma_frames),
        "active_mask": active_mask,
        "luma_base64": base64.b64encode(raw).decode("ascii"),
    }


def compute_fingerprint(
    video_path: Path,
    codec_name: str,
    source_key: str,
    out_path: Path,
) -> dict[str, Any]:
    """Extrae una huella visual de 1 fps en GPU (NVDEC + scale_cuda) y guarda fingerprint.json."""
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-v",
        "error",
        "-hwaccel",
        "cuda",
        "-hwaccel_output_format",
        "cuda",
        *(["-c:v", "av1"] if codec_name == "av1" else []),
        "-i",
        str(video_path),
        "-vf",
        f"fps=1,scale_cuda={FP_WIDTH}:{FP_HEIGHT}:format=nv12,hwdownload,format=nv12",
        "-f",
        "rawvideo",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, check=False)
    if res.returncode != 0:
        raise MediaError(
            f"Fallo al calcular huella visual GPU de {video_path.name}: {res.stderr.decode().strip()}"
        )

    raw = res.stdout
    count = len(raw) // FP_NV12_SIZE
    luma_frames = [
        raw[i * FP_NV12_SIZE : i * FP_NV12_SIZE + FP_LUMA_SIZE] for i in range(count)
    ]
    record = build_fingerprint_record(source_key=source_key, luma_frames=luma_frames)
    write_json_atomic(out_path, record)
    return record


def _decode_normalized_frames(fp: dict[str, Any]) -> tuple[list[list[float] | None], int]:
    raw = base64.b64decode(fp["luma_base64"])
    w = int(fp["width"])
    h = int(fp["height"])
    size = w * h
    count = int(fp["frame_count"])
    mask = fp["active_mask"]
    normalized: list[list[float] | None] = []
    active_count = 0
    for i in range(count):
        if not mask[i]:
            normalized.append(None)
            continue
        frame = raw[i * size : (i + 1) * size]
        mean, std = _frame_stats(frame)
        if std < 1e-6:
            normalized.append(None)
            continue
        inv = 1.0 / (std * math.sqrt(size))
        normalized.append([(p - mean) * inv for p in frame])
        active_count += 1
    return normalized, active_count


def compare_fingerprints(
    fp_a: dict[str, Any],
    fp_b: dict[str, Any],
    max_shift: int = 15,
    mean_threshold: float = 0.90,
    frame_threshold: float = 0.85,
    min_frame_fraction: float = 0.75,
) -> tuple[bool, float, int]:
    """Compara dos huellas visuales con ZNCC permitiendo desfases de ±max_shift segundos."""
    n_a = int(fp_a.get("frame_count") or 0)
    n_b = int(fp_b.get("frame_count") or 0)
    if n_a == 0 or n_b == 0:
        return False, 0.0, 0

    shorter = min(n_a, n_b)
    longer = max(n_a, n_b)
    if shorter >= 10 and (shorter / longer) < 0.70:
        return False, 0.0, 0
    if shorter < 3:
        return False, 0.0, 0

    norm_a, active_a = _decode_normalized_frames(fp_a)
    norm_b, active_b = _decode_normalized_frames(fp_b)
    min_active = min(active_a, active_b)
    if min_active < 3:
        return False, 0.0, 0

    required_overlap = max(3, math.ceil(0.60 * min_active))
    best_mean = -1.0
    best_shift = 0
    best_match = False

    limit = min(max_shift, longer - 1)
    for shift in range(-limit, limit + 1):
        scores: list[float] = []
        start_a = max(0, -shift)
        end_a = min(n_a, n_b - shift)
        for idx_a in range(start_a, end_a):
            vec_a = norm_a[idx_a]
            vec_b = norm_b[idx_a + shift]
            if vec_a is None or vec_b is None:
                continue
            dot = sum(x * y for x, y in zip(vec_a, vec_b, strict=True))
            scores.append(dot)
        if len(scores) < required_overlap:
            continue
        mean_score = sum(scores) / len(scores)
        good_ratio = sum(1 for s in scores if s >= frame_threshold) / len(scores)
        if mean_score > best_mean:
            best_mean = mean_score
            best_shift = shift
            best_match = mean_score >= mean_threshold and good_ratio >= min_frame_fraction

    return best_match, max(best_mean, 0.0), best_shift


@dataclass(frozen=True)
class EventCandidate:
    """Candidato descargado dentro de un mismo evento para deduplicación."""

    source_key: str
    source_index: int
    video_bitrate_bps: int
    width: int
    height: int
    fps: float
    fingerprint: dict[str, Any] | None


@dataclass(frozen=True)
class DuplicateDecision:
    """Decisión de duplicado respecto a la fuente ganadora del evento."""

    duplicate_key: str
    winner_key: str
    similarity: float
    reason: str


def _quality_rank(c: EventCandidate) -> tuple[int, int, float, int]:
    """Orden FR-003a: mayor bitrate, luego mayor resolución, luego fps, luego orden original."""
    return (c.video_bitrate_bps, c.width * c.height, c.fps, -c.source_index)


def _format_quality(c: EventCandidate) -> str:
    mbps = c.video_bitrate_bps / 1_000_000
    return f"{mbps:.2f} Mbps, {c.width}x{c.height}"


def select_event_winners(
    candidates: list[EventCandidate],
    max_shift: int = 15,
) -> dict[str, DuplicateDecision]:
    """Agrupa vídeos idénticos dentro de un evento y devuelve el mapa duplicate_key -> decisión."""
    n = len(candidates)
    if n < 2:
        return {}

    parent = list(range(n))
    pair_sim: dict[tuple[int, int], float] = {}

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x: int, y: int) -> None:
        rx, ry = find(x), find(y)
        if rx != ry:
            parent[ry] = rx

    for i in range(n):
        for j in range(i + 1, n):
            ci, cj = candidates[i], candidates[j]
            if ci.source_key == cj.source_key:
                union(i, j)
                pair_sim[(i, j)] = 1.0
                continue
            if ci.fingerprint is None or cj.fingerprint is None:
                continue
            matched, sim, _ = compare_fingerprints(
                ci.fingerprint, cj.fingerprint, max_shift=max_shift
            )
            if matched:
                union(i, j)
                pair_sim[(i, j)] = sim

    groups: dict[int, list[int]] = {}
    for idx in range(n):
        groups.setdefault(find(idx), []).append(idx)

    decisions: dict[str, DuplicateDecision] = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        winner_idx = max(members, key=lambda idx: _quality_rank(candidates[idx]))
        winner = candidates[winner_idx]
        for idx in members:
            if idx == winner_idx:
                continue
            loser = candidates[idx]
            key_pair = (min(idx, winner_idx), max(idx, winner_idx))
            sim = pair_sim.get(key_pair, 1.0)
            reason = (
                f"Mismo vídeo que {winner.source_key}; menor detalle "
                f"({_format_quality(loser)} frente a {_format_quality(winner)})"
            )
            decisions[loser.source_key] = DuplicateDecision(
                duplicate_key=loser.source_key,
                winner_key=winner.source_key,
                similarity=sim,
                reason=reason,
            )

    return decisions
