"""Persistencia atómica, rutas canónicas y máquina de estados de fuentes."""

from __future__ import annotations

import json
import os
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from p6_pipeline.models import (
    DEFAULT_FINE,
    DEFAULT_QP,
    SCHEMA_VERSION,
    STEP_NAMES,
    SourceSpec,
    default_pipeline_params,
)
from p6_pipeline.trash import trash_paths


def utc_now_iso() -> str:
    """Devuelve la marca temporal UTC actual en ISO-8601."""
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def write_json_atomic(path: Path, data: Any) -> None:
    """Escribe JSON en archivo temporal hermano y lo sustituye con os.replace."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_name(path.name + ".tmp")
    tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, path)


def read_json(path: Path) -> dict[str, Any] | None:
    """Lee un archivo JSON si existe; devuelve None si falta."""
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- rutas canónicas


def video_source_dir(repo_root: Path, source_key: str) -> Path:
    return repo_root / "video" / "sources" / source_key


def frame_source_dir(repo_root: Path, event_slug: str, source_key: str) -> Path:
    return repo_root / "frames" / "events" / event_slug / source_key


def relevant_source_dir(repo_root: Path, event_slug: str, source_key: str) -> Path:
    return repo_root / "relevant" / event_slug / source_key


def notes_file_path(repo_root: Path, event_slug: str, source_key: str) -> Path:
    return repo_root / "analysis" / "notes" / f"{event_slug}__{source_key}.json"


# ---------------------------------------------------------------- estado de fuente


def new_source_state(
    source: SourceSpec,
    qp: int = DEFAULT_QP,
    fine: float = DEFAULT_FINE,
) -> dict[str, Any]:
    """Inicializa el diccionario state.json de una fuente."""
    return {
        "schema_version": SCHEMA_VERSION,
        "event_name": source.event_name,
        "event_date": source.event_date,
        "event_slug": source.event_slug,
        "source_key": source.source_key,
        "url": source.url,
        "status": "pending",
        "duplicate_of": None,
        "duplicate_similarity": None,
        "duplicate_reason": None,
        "error_step": None,
        "error_message": None,
        "steps": {
            step: {"status": "pending", "started_at": None, "completed_at": None, "detail": None}
            for step in STEP_NAMES
        },
        "counts": {
            "extracted": 0,
            "after_dedup": 0,
            "after_clean": 0,
            "prepared": 0,
            "mosaics": 0,
        },
        "params": default_pipeline_params(qp=qp, fine=fine),
        "updated_at": utc_now_iso(),
    }


def load_or_init_state(
    repo_root: Path,
    source: SourceSpec,
    qp: int = DEFAULT_QP,
    fine: float = DEFAULT_FINE,
) -> dict[str, Any]:
    """Carga state.json si existe o crea uno nuevo sin escribirlo aún."""
    state_path = frame_source_dir(repo_root, source.event_slug, source.source_key) / "state.json"
    existing = read_json(state_path)
    if existing is not None:
        # Garantizar que todos los pasos existan
        steps = existing.setdefault("steps", {})
        for step in STEP_NAMES:
            steps.setdefault(
                step,
                {"status": "pending", "started_at": None, "completed_at": None, "detail": None},
            )
        existing["event_name"] = source.event_name
        existing["event_date"] = source.event_date
        if existing.get("status") == "error":
            # data-model.md §4.1: una nueva ejecución reintenta desde el paso fallido.
            # in_progress hace que run recoja antes los restos parciales de ese paso.
            failed = existing.get("error_step")
            if failed in steps:
                steps[failed]["status"] = "in_progress"
            existing["status"] = "in_progress"
            existing["error_step"] = None
            existing["error_message"] = None
        return existing
    return new_source_state(source, qp=qp, fine=fine)


def save_state(repo_root: Path, state: dict[str, Any]) -> Path:
    state["updated_at"] = utc_now_iso()
    path = frame_source_dir(repo_root, state["event_slug"], state["source_key"]) / "state.json"
    write_json_atomic(path, state)
    return path


def mark_step_started(state: dict[str, Any], step: str) -> None:
    state["status"] = "in_progress"
    state["error_step"] = None
    state["error_message"] = None
    entry = state["steps"][step]
    entry["status"] = "in_progress"
    entry["started_at"] = utc_now_iso()
    entry["completed_at"] = None


def mark_step_completed(state: dict[str, Any], step: str, detail: str | None = None) -> None:
    entry = state["steps"][step]
    entry["status"] = "completed"
    entry["completed_at"] = utc_now_iso()
    if detail is not None:
        entry["detail"] = detail


def mark_source_error(state: dict[str, Any], step: str, message: str) -> None:
    state["status"] = "error"
    state["error_step"] = step
    state["error_message"] = message
    entry = state["steps"][step]
    entry["status"] = "error"
    entry["detail"] = message


def mark_source_duplicate(
    state: dict[str, Any],
    winner_key: str,
    similarity: float,
    reason: str,
) -> None:
    state["status"] = "duplicate"
    state["duplicate_of"] = winner_key
    state["duplicate_similarity"] = round(similarity, 4)
    state["duplicate_reason"] = reason
    for step in ("extract", "dedup", "clean", "enhance", "mosaics"):
        if state["steps"][step]["status"] in {"pending", "in_progress"}:
            state["steps"][step]["status"] = "skipped_duplicate"
            state["steps"][step]["detail"] = reason


def clear_duplicate_mark(state: dict[str, Any]) -> None:
    """Revierte la marca de duplicado si la fuente ganadora ya no está en sources.yml."""
    if state.get("status") != "duplicate":
        return
    state["duplicate_of"] = None
    state["duplicate_similarity"] = None
    state["duplicate_reason"] = None
    for step in ("extract", "dedup", "clean", "enhance", "mosaics"):
        if state["steps"][step]["status"] == "skipped_duplicate":
            state["steps"][step]["status"] = "pending"
            state["steps"][step]["detail"] = None
    all_done = all(state["steps"][s]["status"] == "completed" for s in STEP_NAMES)
    state["status"] = "ready" if all_done else "in_progress"


# ---------------------------------------------------------------- comprobación de pasos y recuperación


def is_download_cached(video_dir: Path) -> bool:
    """Comprueba si la caché compartida video/sources/<source_key>/ está completa."""
    video_file = video_dir / "video.mkv"
    meta_file = video_dir / "download.json"
    return video_file.is_file() and video_file.stat().st_size > 0 and meta_file.is_file()


def is_step_complete(
    state: dict[str, Any],
    step: str,
    source_dir: Path,
    video_dir: Path,
) -> bool:
    """Devuelve True si el paso figura completo y sus artefactos mínimos existen en disco."""
    if state["steps"].get(step, {}).get("status") != "completed":
        if step == "download" and is_download_cached(video_dir):
            return True
        return bool(step == "fingerprint" and (video_dir / "fingerprint.json").is_file())

    if step == "download":
        return is_download_cached(video_dir)
    if step == "fingerprint":
        return (video_dir / "fingerprint.json").is_file()
    if step == "extract":
        return (source_dir / "frames_manifest.json").is_file()
    if step == "dedup":
        return (source_dir / "frames_manifest.json").is_file()
    if step == "clean":
        return (source_dir / "frames_manifest.json").is_file()
    if step == "enhance":
        manifest = read_json(source_dir / "frames_manifest.json")
        if manifest is None:
            return False
        kept = [f for f in manifest.get("frames", []) if f.get("disposition") == "kept"]
        prepared_dir = source_dir / "prepared"
        return all((prepared_dir / f"{f['frame_id']}.avif").is_file() for f in kept)
    if step == "mosaics":
        idx = read_json(source_dir / "mosaics" / "mosaics_index.json")
        if idx is None:
            return False
        return all((source_dir / "mosaics" / Path(m["path"]).name).is_file() for m in idx["mosaics"])
    return False


def recover_interrupted_step(step: str, source_dir: Path, video_dir: Path) -> None:
    """Limpia artefactos parciales de un paso interrumpido antes de reintentarlo.

    Envía fotogramas y mosaicos parciales a gio trash en lugar de borrarlos.
    """
    if step == "download":
        staging = video_dir / ".staging"
        if staging.is_dir():
            leftovers = [child for child in staging.iterdir() if child.is_file()]
            if leftovers:
                trash_paths(leftovers)
            try:
                staging.rmdir()
            except OSError:
                pass
    elif step == "extract":
        to_trash: list[Path] = []
        for candidate_dir in (source_dir / "raw" / ".staging", source_dir / "raw"):
            if candidate_dir.is_dir():
                to_trash.extend(sorted(candidate_dir.glob("*.avif")))
        if to_trash:
            trash_paths(to_trash)
        staging = source_dir / "raw" / ".staging"
        if staging.is_dir():
            try:
                staging.rmdir()
            except OSError:
                pass
    elif step == "enhance":
        to_trash = []
        for candidate_dir in (source_dir / "prepared" / ".staging", source_dir / "prepared"):
            if candidate_dir.is_dir():
                to_trash.extend(sorted(candidate_dir.glob("*.avif")))
        if to_trash:
            trash_paths(to_trash)
        staging = source_dir / "prepared" / ".staging"
        if staging.is_dir():
            try:
                staging.rmdir()
            except OSError:
                pass
    elif step == "mosaics":
        mosaics_dir = source_dir / "mosaics"
        if mosaics_dir.is_dir():
            to_trash = sorted(mosaics_dir.glob("*.webp"))
            if to_trash:
                trash_paths(to_trash)


def missing_steps_for_ready(state: dict[str, Any] | None) -> list[str]:
    """Devuelve los pasos que faltan para que la fuente esté lista para revisión."""
    if state is None:
        return list(STEP_NAMES)
    steps = state.get("steps", {})
    return [s for s in STEP_NAMES if steps.get(s, {}).get("status") != "completed"]
