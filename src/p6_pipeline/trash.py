"""Utilidades de prioridad baja, papelera segura (gio trash), GPU y disco."""

from __future__ import annotations

import os
import shutil
import subprocess
from collections.abc import Iterable
from pathlib import Path


def apply_low_priority() -> None:
    """Aplica prioridad mínima de CPU (nice 19) y disco (ionice -c3)."""
    try:
        current = os.nice(0)
        if current < 19:
            os.nice(19 - current)
    except OSError:
        pass

    ionice_bin = shutil.which("ionice")
    if ionice_bin:
        subprocess.run(
            [ionice_bin, "-c3", "-p", str(os.getpid())],
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def trash_paths(paths: Iterable[Path], batch_size: int = 500) -> int:
    """Envía rutas existentes a la papelera con gio trash en lotes.

    Nunca borra vídeos ni fotogramas de forma definitiva.
    """
    existing = [str(p) for p in paths if Path(p).exists()]
    if not existing:
        return 0
    for start in range(0, len(existing), batch_size):
        chunk = existing[start : start + batch_size]
        subprocess.run(["gio", "trash", *chunk], check=True)
    return len(existing)


def check_disk_space(path: Path, min_free_gb: float = 2.0) -> tuple[bool, float]:
    """Comprueba el espacio libre disponible en GiB en el sistema de archivos."""
    target = path
    while not target.exists() and target != target.parent:
        target = target.parent
    usage = shutil.disk_usage(target)
    free_gb = usage.free / (1024**3)
    return free_gb >= min_free_gb, free_gb


def check_system_tools(
    require_gpu: bool = True,
    require_typst: bool = False,
) -> list[str]:
    """Devuelve la lista de herramientas o capacidades GPU ausentes."""
    missing: list[str] = []
    required_bins = ["ffmpeg", "ffprobe", "yt-dlp", "gio"]
    if require_typst:
        required_bins.append("typst")

    for binary in required_bins:
        if shutil.which(binary) is None:
            missing.append(binary)

    if require_gpu and "ffmpeg" not in missing:
        try:
            import cupy as cp

            if cp.cuda.runtime.getDeviceCount() <= 0:
                missing.append("GPU CUDA (sin dispositivos detectados)")
        except (ImportError, OSError, RuntimeError):
            missing.append("CuPy/CUDA (cupy-cuda13x no disponible)")

        enc = subprocess.run(
            ["ffmpeg", "-hide_banner", "-encoders"],
            capture_output=True,
            text=True,
            check=False,
        )
        if "av1_nvenc" not in enc.stdout:
            missing.append("ffmpeg encoder av1_nvenc")

        flt = subprocess.run(
            ["ffmpeg", "-hide_banner", "-filters"],
            capture_output=True,
            text=True,
            check=False,
        )
        for name in ("nlmeans_opencl", "unsharp_opencl", "scale_cuda"):
            if name not in flt.stdout:
                missing.append(f"ffmpeg filter {name}")

    return missing
