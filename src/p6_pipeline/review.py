"""Orquestación determinista de revisión en dos pasadas, registro de notas y relevantes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from p6_pipeline.frames import format_filename_hms
from p6_pipeline.models import (
    SCHEMA_VERSION,
    VALID_LEGIBILITY,
    PreconditionError,
    SourcesValidationError,
)
from p6_pipeline.mosaics import export_candidate_png
from p6_pipeline.sources import load_sources
from p6_pipeline.state import (
    frame_source_dir,
    missing_steps_for_ready,
    notes_file_path,
    read_json,
    relevant_source_dir,
    utc_now_iso,
    write_json_atomic,
)


def _load_or_init_registry(
    repo_root: Path,
    event_slug: str,
    source_key: str,
    state: dict[str, Any],
    manifest: dict[str, Any],
) -> dict[str, Any]:
    path = notes_file_path(repo_root, event_slug, source_key)
    existing = read_json(path)
    kept_count = sum(1 for f in manifest.get("frames", []) if f.get("disposition") == "kept")
    if existing is not None:
        existing["prepared_frame_count"] = kept_count
        existing.setdefault("notes", {})
        return existing
    return {
        "schema_version": SCHEMA_VERSION,
        "event_name": state["event_name"],
        "event_date": state["event_date"],
        "event_slug": event_slug,
        "source_key": source_key,
        "url": state["url"],
        "video_title": manifest.get("video_title") or source_key,
        "prepared_frame_count": kept_count,
        "notes": {},
        "updated_at": utc_now_iso(),
    }


def _require_ready_source(
    repo_root: Path,
    event_slug: str,
    source_key: str,
) -> tuple[Path, dict[str, Any], dict[str, Any]]:
    source_dir = frame_source_dir(repo_root, event_slug, source_key)
    state = read_json(source_dir / "state.json")
    if state is None:
        raise PreconditionError(
            f"La fuente '{event_slug}/{source_key}' no tiene preparación iniciada. Ejecuta ./RUNME.sh."
        )
    if state.get("status") == "duplicate":
        raise PreconditionError(
            f"La fuente '{event_slug}/{source_key}' está marcada como duplicada de '{state.get('duplicate_of')}'."
        )
    if state.get("status") != "ready":
        missing = missing_steps_for_ready(state)
        raise PreconditionError(
            f"La fuente '{event_slug}/{source_key}' no tiene preparación completa "
            f"(faltan: {', '.join(missing)}). Ejecuta ./RUNME.sh primero."
        )
    manifest = read_json(source_dir / "frames_manifest.json")
    if manifest is None:
        raise PreconditionError(
            f"Falta frames_manifest.json en '{event_slug}/{source_key}'. Ejecuta ./RUNME.sh."
        )
    return source_dir, state, manifest


def review_status(
    repo_root: Path,
    sources_path: Path,
    batch_mosaics: int = 3,
) -> dict[str, Any]:
    """Devuelve el estado de revisión de todas las fuentes de sources.yml."""
    events = load_sources(sources_path)
    ready_sources: list[dict[str, Any]] = []
    incomplete_sources: list[dict[str, Any]] = []
    duplicate_sources: list[dict[str, Any]] = []
    error_sources: list[dict[str, Any]] = []

    for event in events:
        for source in event.sources:
            source_dir = frame_source_dir(repo_root, source.event_slug, source.source_key)
            state = read_json(source_dir / "state.json")
            if state is None:
                incomplete_sources.append(
                    {
                        "event_name": event.name,
                        "event_slug": source.event_slug,
                        "source_key": source.source_key,
                        "status": "pending",
                        "missing_steps": missing_steps_for_ready(None),
                        "action": "Ejecuta ./RUNME.sh para completar la preparación antes de revisar.",
                    }
                )
                continue

            status = state.get("status")
            if status == "duplicate":
                duplicate_sources.append(
                    {
                        "event_name": event.name,
                        "event_slug": source.event_slug,
                        "source_key": source.source_key,
                        "duplicate_of": state.get("duplicate_of"),
                        "duplicate_reason": state.get("duplicate_reason"),
                    }
                )
                continue
            if status == "error":
                error_sources.append(
                    {
                        "event_name": event.name,
                        "event_slug": source.event_slug,
                        "source_key": source.source_key,
                        "error_step": state.get("error_step"),
                        "error_message": state.get("error_message"),
                    }
                )
                continue
            if status != "ready":
                incomplete_sources.append(
                    {
                        "event_name": event.name,
                        "event_slug": source.event_slug,
                        "source_key": source.source_key,
                        "status": status,
                        "missing_steps": missing_steps_for_ready(state),
                        "action": "Ejecuta ./RUNME.sh para completar la preparación antes de revisar.",
                    }
                )
                continue

            manifest = read_json(source_dir / "frames_manifest.json") or {"frames": []}
            kept_ids = [
                f["frame_id"] for f in manifest.get("frames", []) if f.get("disposition") == "kept"
            ]
            reg = read_json(notes_file_path(repo_root, source.event_slug, source.source_key))
            reviewed_ids = set((reg or {}).get("notes", {}).keys())
            pending_set = set(kept_ids) - reviewed_ids
            prepared_count = len(kept_ids)
            reviewed_count = len(set(kept_ids) & reviewed_ids)
            pending_count = len(pending_set)
            coverage_pct = (
                round(100.0 * reviewed_count / prepared_count, 2) if prepared_count > 0 else 100.0
            )

            mosaic_idx = read_json(source_dir / "mosaics" / "mosaics_index.json") or {"mosaics": []}
            pending_sheets: list[dict[str, Any]] = []
            for sheet in mosaic_idx.get("mosaics", []):
                sheet_pending = [fid for fid in sheet.get("frame_ids", []) if fid in pending_set]
                if sheet_pending:
                    pending_sheets.append(
                        {
                            "mosaic_id": sheet["mosaic_id"],
                            "path": sheet["path"],
                            "pending_frame_ids": sheet_pending,
                        }
                    )

            batches: list[dict[str, Any]] = []
            step_size = max(1, batch_mosaics)
            for idx in range(0, len(pending_sheets), step_size):
                batches.append(
                    {
                        "batch_id": len(batches) + 1,
                        "mosaics": pending_sheets[idx : idx + step_size],
                    }
                )

            ready_sources.append(
                {
                    "event_name": event.name,
                    "event_date": event.date,
                    "event_slug": source.event_slug,
                    "source_key": source.source_key,
                    "video_title": manifest.get("video_title") or source.source_key,
                    "prepared_count": prepared_count,
                    "reviewed_count": reviewed_count,
                    "pending_count": pending_count,
                    "coverage_pct": coverage_pct,
                    "pending_mosaic_batches": batches,
                }
            )

    return {
        "ready_sources": ready_sources,
        "incomplete_sources": incomplete_sources,
        "duplicate_sources": duplicate_sources,
        "error_sources": error_sources,
    }


def record_triage(
    repo_root: Path,
    event_slug: str,
    source_key: str,
    payload: dict[str, Any],
    candidate_batch_size: int = 6,
) -> dict[str, Any]:
    """Valida Pasada 1, guarda non_candidates y exporta candidatos a PNG para Pasada 2."""
    source_dir, state, manifest = _require_ready_source(repo_root, event_slug, source_key)

    if not isinstance(payload, dict):
        raise SourcesValidationError(["El JSON de triaje debe ser un objeto con candidates y non_candidates."])
    candidates = payload.get("candidates")
    non_candidates = payload.get("non_candidates")
    if not isinstance(candidates, list) or not isinstance(non_candidates, list):
        raise SourcesValidationError(["'candidates' y 'non_candidates' deben ser listas de frame_id."])

    kept_by_id = {
        f["frame_id"]: f for f in manifest.get("frames", []) if f.get("disposition") == "kept"
    }
    errors: list[str] = []

    cand_set: set[str] = set()
    for fid in candidates:
        if not isinstance(fid, str) or fid not in kept_by_id:
            errors.append(f"candidate inválido o ausente en preparados: '{fid}'")
        else:
            cand_set.add(fid)

    non_set: set[str] = set()
    for fid in non_candidates:
        if not isinstance(fid, str) or fid not in kept_by_id:
            errors.append(f"non_candidate inválido o ausente en preparados: '{fid}'")
        else:
            non_set.add(fid)

    overlap = sorted(cand_set & non_set)
    if overlap:
        errors.append(f"frame_id presentes en candidates y non_candidates a la vez: {overlap}")

    if errors:
        raise SourcesValidationError(errors)

    registry = _load_or_init_registry(repo_root, event_slug, source_key, state, manifest)
    now = utc_now_iso()
    for fid in sorted(non_set):
        entry = kept_by_id[fid]
        registry["notes"][fid] = {
            "frame_id": fid,
            "source_key": source_key,
            "timestamp_seconds": entry["source_timestamp_seconds"],
            "timestamp_hms": entry["source_timestamp_hms"],
            "status": "reviewed_non_candidate",
            "description": "Visto en mosaico, no candidato.",
            "text_items": [],
            "visible_text": None,
            "languages": [],
            "translation_es": None,
            "relevance": 1,
            "reason": "Descartado en primera pasada de mosaicos.",
            "reviewed_at": now,
        }
    registry["updated_at"] = now
    write_json_atomic(notes_file_path(repo_root, event_slug, source_key), registry)

    prepared_dir = source_dir / "prepared"
    candidates_dir = source_dir / "candidates"
    exported: list[dict[str, Any]] = []
    for fid in sorted(cand_set):
        entry = kept_by_id[fid]
        out_png = export_candidate_png(
            prepared_dir / f"{fid}.avif",
            candidates_dir / f"{fid}.png",
        )
        exported.append(
            {
                "frame_id": fid,
                "png_path": str(out_png.relative_to(repo_root)),
                "timestamp_seconds": entry["source_timestamp_seconds"],
                "timestamp_hms": entry["source_timestamp_hms"],
            }
        )

    step = max(1, candidate_batch_size)
    candidate_batches = [
        {
            "batch_id": (i // step) + 1,
            "candidates": exported[i : i + step],
        }
        for i in range(0, len(exported), step)
    ]

    return {
        "event_slug": event_slug,
        "source_key": source_key,
        "recorded_non_candidates": len(non_set),
        "exported_candidates": len(exported),
        "candidate_batches": candidate_batches,
    }


def record_notes(
    repo_root: Path,
    event_slug: str,
    source_key: str,
    payload: list[dict[str, Any]],
) -> dict[str, Any]:
    """Valida notas de Pasada 2 según FR-022 y las fusiona en analysis/notes/."""
    _, state, manifest = _require_ready_source(repo_root, event_slug, source_key)

    if not isinstance(payload, list):
        raise SourcesValidationError(["El JSON de notas debe ser una lista de objetos FrameNote."])

    kept_by_id = {
        f["frame_id"]: f for f in manifest.get("frames", []) if f.get("disposition") == "kept"
    }
    errors: list[str] = []
    validated_notes: list[dict[str, Any]] = []
    now = utc_now_iso()

    for idx, item in enumerate(payload):
        if not isinstance(item, dict):
            errors.append(f"nota #{idx + 1}: debe ser un objeto JSON")
            continue
        fid = item.get("frame_id")
        if not isinstance(fid, str) or fid not in kept_by_id:
            errors.append(f"nota #{idx + 1}: frame_id inválido '{fid}'")
            continue

        desc = item.get("description")
        if not isinstance(desc, str) or not desc.strip():
            errors.append(f"frame {fid}: 'description' debe ser texto no vacío")
        reason = item.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"frame {fid}: 'reason' debe ser texto no vacío")

        rel = item.get("relevance")
        if isinstance(rel, bool) or not isinstance(rel, int) or not 1 <= rel <= 5:
            errors.append(f"frame {fid}: 'relevance' debe ser entero de 1 a 5")

        text_items = item.get("text_items")
        if not isinstance(text_items, list):
            errors.append(f"frame {fid}: 'text_items' debe ser una lista")
            text_items = []
        else:
            for s_idx, snippet in enumerate(text_items):
                if not isinstance(snippet, dict):
                    errors.append(f"frame {fid} text_items[{s_idx}]: debe ser un objeto")
                    continue
                if not isinstance(snippet.get("text"), str) or not snippet["text"].strip():
                    errors.append(f"frame {fid} text_items[{s_idx}]: 'text' vacío")
                if not isinstance(snippet.get("language"), str) or not snippet["language"].strip():
                    errors.append(f"frame {fid} text_items[{s_idx}]: 'language' vacío")
                if snippet.get("legibility") not in VALID_LEGIBILITY:
                    errors.append(
                        f"frame {fid} text_items[{s_idx}]: 'legibility' debe ser clear, partial o uncertain"
                    )

        visible_text = item.get("visible_text")
        languages = item.get("languages")
        translation_es = item.get("translation_es")

        if not isinstance(languages, list) or not all(isinstance(lang, str) and lang.strip() for lang in languages):
            errors.append(f"frame {fid}: 'languages' debe ser lista de códigos de idioma")
            languages = []

        if len(text_items) == 0 and visible_text is None:
            if languages:
                errors.append(f"frame {fid}: sin texto visible, 'languages' debe ir vacío")
            if translation_es is not None:
                errors.append(f"frame {fid}: sin texto visible, 'translation_es' debe ser null")
        else:
            if not isinstance(visible_text, str) or not visible_text.strip():
                errors.append(f"frame {fid}: con texto presente, 'visible_text' no puede ir vacío")
            if not languages:
                errors.append(f"frame {fid}: con texto presente, 'languages' no puede ir vacío")
            non_es = [lang for lang in languages if lang.lower() != "es"]
            if non_es and (not isinstance(translation_es, str) or not translation_es.strip()):
                errors.append(
                    f"frame {fid}: hay texto en {non_es} y falta 'translation_es' al español"
                )
            if not non_es and translation_es is not None:
                errors.append(
                    f"frame {fid}: todo el texto está en español, 'translation_es' debe ser null"
                )

        if not errors:
            entry = kept_by_id[fid]
            validated_notes.append(
                {
                    "frame_id": fid,
                    "source_key": source_key,
                    "timestamp_seconds": entry["source_timestamp_seconds"],
                    "timestamp_hms": entry["source_timestamp_hms"],
                    "status": "reviewed_candidate",
                    "description": desc.strip(),
                    "text_items": text_items,
                    "visible_text": visible_text.strip() if isinstance(visible_text, str) else None,
                    "languages": languages,
                    "translation_es": translation_es.strip()
                    if isinstance(translation_es, str)
                    else None,
                    "relevance": rel,
                    "reason": reason.strip(),
                    "reviewed_at": now,
                }
            )

    if errors:
        raise SourcesValidationError(errors)

    registry = _load_or_init_registry(repo_root, event_slug, source_key, state, manifest)
    for note in validated_notes:
        registry["notes"][note["frame_id"]] = note
    registry["updated_at"] = now
    write_json_atomic(notes_file_path(repo_root, event_slug, source_key), registry)

    prepared_count = len(kept_by_id)
    reviewed_count = len(set(kept_by_id.keys()) & set(registry["notes"].keys()))
    pending_count = prepared_count - reviewed_count
    relevant_4_plus = sum(
        1
        for n in registry["notes"].values()
        if n.get("status") == "reviewed_candidate" and int(n.get("relevance") or 0) >= 4
    )
    return {
        "event_slug": event_slug,
        "source_key": source_key,
        "recorded_notes": len(validated_notes),
        "reviewed_count": reviewed_count,
        "pending_count": pending_count,
        "coverage_pct": round(100.0 * reviewed_count / prepared_count, 2) if prepared_count else 100.0,
        "relevant_at_4_plus": relevant_4_plus,
    }


def collect_relevant(
    repo_root: Path,
    sources_path: Path,
    min_relevance: int = 4,
) -> dict[str, Any]:
    """Copia a relevant/ (como PNG sin pérdida) los fotogramas con relevance >= min_relevance."""
    events = load_sources(sources_path)
    copied: list[str] = []
    skipped: list[str] = []

    for event in events:
        for source in event.sources:
            source_dir = frame_source_dir(repo_root, source.event_slug, source.source_key)
            state = read_json(source_dir / "state.json")
            if state is not None and state.get("status") == "duplicate":
                continue

            reg = read_json(notes_file_path(repo_root, source.event_slug, source.source_key))
            if reg is None:
                continue

            prepared_dir = source_dir / "prepared"
            rel_dir = relevant_source_dir(repo_root, source.event_slug, source.source_key)

            for fid, note in sorted(reg.get("notes", {}).items()):
                if note.get("status") != "reviewed_candidate":
                    continue
                if int(note.get("relevance") or 0) < min_relevance:
                    continue
                src_avif = prepared_dir / f"{fid}.avif"
                if not src_avif.is_file():
                    continue
                ts_tag = format_filename_hms(float(note.get("timestamp_seconds") or 0.0))
                dst_png = rel_dir / f"{fid}_{ts_tag}.png"
                rel_dst = str(dst_png.relative_to(repo_root))
                if dst_png.is_file() and dst_png.stat().st_size > 0:
                    skipped.append(rel_dst)
                    continue
                export_candidate_png(src_avif, dst_png)
                copied.append(rel_dst)

    return {
        "min_relevance": min_relevance,
        "copied_count": len(copied),
        "skipped_count": len(skipped),
        "copied": copied,
        "skipped": skipped,
    }
