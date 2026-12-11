from pathlib import Path

import pytest
from PIL import Image

from p6_pipeline.models import STEP_NAMES, PreconditionError, SourcesValidationError
from p6_pipeline.mosaics import build_mosaics
from p6_pipeline.review import (
    collect_relevant,
    record_notes,
    record_triage,
    review_status,
)
from p6_pipeline.state import frame_source_dir, write_json_atomic


def _create_prepared_fixture(tmp_path: Path, status: str = "ready") -> tuple[Path, str, str]:
    tmp_path.mkdir(parents=True, exist_ok=True)
    sources_yml = tmp_path / "sources.yml"
    sources_yml.write_text(
        "- event: Demo Showcase\n"
        "  date: 2026/06/07\n"
        "  sources:\n"
        "    - https://www.youtube.com/watch?v=DemoVid1234\n",
        encoding="utf-8",
    )
    event_slug = "2026-06-07-demo-showcase"
    source_key = "yt-DemoVid1234__full"
    sdir = frame_source_dir(tmp_path, event_slug, source_key)
    prepared = sdir / "prepared"
    prepared.mkdir(parents=True)

    frames = []
    for idx in range(1, 5):
        fid = f"{idx:06d}"
        img = Image.new("RGB", (64, 36), (20 * idx, 80, 40))
        # Pillow guarda PNG con extensión .avif para fixture de test sin depender de libavif encoder
        img.save(prepared / f"{fid}.avif", format="PNG")
        frames.append(
            {
                "frame_id": fid,
                "frame_number": idx,
                "pts_seconds": float(idx * 10),
                "source_timestamp_seconds": float(idx * 10),
                "source_timestamp_hms": f"00:{idx * 10:02d}",
                "is_keyframe": idx == 1,
                "disposition": "kept",
                "merged_from": [],
                "clean_metrics": {"y_std": 20.0, "content_range": 90.0},
                "enhanced": True,
            }
        )

    write_json_atomic(
        sdir / "frames_manifest.json",
        {
            "schema_version": 1,
            "event_slug": event_slug,
            "source_key": source_key,
            "video_title": "Persona 6 Teaser",
            "section_start_seconds": 0.0,
            "frames": frames,
        },
    )
    steps = {
        s: {"status": "completed" if status == "ready" else "pending", "started_at": None, "completed_at": None, "detail": None}
        for s in STEP_NAMES
    }
    write_json_atomic(
        sdir / "state.json",
        {
            "schema_version": 1,
            "event_name": "Demo Showcase",
            "event_date": "2026/06/07",
            "event_slug": event_slug,
            "source_key": source_key,
            "url": "https://www.youtube.com/watch?v=DemoVid1234",
            "status": status,
            "duplicate_of": None,
            "duplicate_similarity": None,
            "duplicate_reason": None,
            "error_step": None,
            "error_message": None,
            "steps": steps,
            "counts": {"extracted": 4, "after_dedup": 4, "after_clean": 4, "prepared": 4, "mosaics": 1},
            "params": {},
            "updated_at": "2026-12-11T00:00:00Z",
        },
    )
    build_mosaics(sdir, tmp_path, cols=2, rows=2, tile_w=64, tile_h=36)
    return sources_yml, event_slug, source_key


def test_two_pass_review_reaches_100_pct_and_copies_relevant(tmp_path: Path):
    sources_yml, event_slug, source_key = _create_prepared_fixture(tmp_path, status="ready")

    st0 = review_status(tmp_path, sources_yml)
    assert len(st0["ready_sources"]) == 1
    assert st0["ready_sources"][0]["pending_count"] == 4
    assert len(st0["ready_sources"][0]["pending_mosaic_batches"]) == 1

    # Pasada 1: 000001 y 000003 candidatos; 000002 y 000004 no candidatos
    tri = record_triage(
        tmp_path,
        event_slug,
        source_key,
        {"candidates": ["000001", "000003"], "non_candidates": ["000002", "000004"]},
    )
    assert tri["recorded_non_candidates"] == 2
    assert tri["exported_candidates"] == 2
    assert (tmp_path / "frames" / "events" / event_slug / source_key / "candidates" / "000001.png").is_file()

    # Pasada 2: notas con texto japonés traducido y sin texto
    notes_res = record_notes(
        tmp_path,
        event_slug,
        source_key,
        [
            {
                "frame_id": "000001",
                "description": "Cartel verde de estación de metro.",
                "text_items": [{"text": "渋谷駅", "language": "ja", "legibility": "clear"}],
                "visible_text": "渋谷駅",
                "languages": ["ja"],
                "translation_es": "Estación de Shibuya",
                "relevance": 5,
                "reason": "Ubicación explícita en japonés.",
            },
            {
                "frame_id": "000003",
                "description": "Silueta de personaje sin texto.",
                "text_items": [],
                "visible_text": None,
                "languages": [],
                "translation_es": None,
                "relevance": 3,
                "reason": "Plano breve sin detalles claros.",
            },
        ],
    )
    assert notes_res["coverage_pct"] == 100.0
    assert notes_res["pending_count"] == 0
    assert notes_res["relevant_at_4_plus"] == 1

    # Repetir review_status confirma incrementalidad (0 pendientes)
    st1 = review_status(tmp_path, sources_yml)
    assert st1["ready_sources"][0]["pending_count"] == 0
    assert st1["ready_sources"][0]["pending_mosaic_batches"] == []

    # Copiar relevantes (>= 4) sin tocar prepared/
    rel = collect_relevant(tmp_path, sources_yml, min_relevance=4)
    assert rel["copied_count"] == 1
    assert (tmp_path / "relevant" / event_slug / source_key / "000001_0h00m10s.png").is_file()
    assert (tmp_path / "frames" / "events" / event_slug / source_key / "prepared" / "000001.avif").is_file()


def test_review_rejects_incomplete_source_and_invalid_notes(tmp_path: Path):
    _, event_slug, source_key = _create_prepared_fixture(tmp_path, status="in_progress")
    with pytest.raises(PreconditionError):
        record_triage(tmp_path, event_slug, source_key, {"candidates": ["000001"], "non_candidates": []})

    sources_yml, ev2, sk2 = _create_prepared_fixture(tmp_path / "sub", status="ready")
    with pytest.raises(SourcesValidationError):
        # Falta traducción al español para texto japonés
        record_notes(
            tmp_path / "sub",
            ev2,
            sk2,
            [
                {
                    "frame_id": "000001",
                    "description": "Cartel.",
                    "text_items": [{"text": "渋谷", "language": "ja", "legibility": "clear"}],
                    "visible_text": "渋谷",
                    "languages": ["ja"],
                    "translation_es": None,
                    "relevance": 5,
                    "reason": "Cartel.",
                }
            ],
        )
    with pytest.raises(SourcesValidationError):
        # Texto presente con languages vacío debe fallar
        record_notes(
            tmp_path / "sub",
            ev2,
            sk2,
            [
                {
                    "frame_id": "000001",
                    "description": "Cartel.",
                    "text_items": [{"text": "渋谷", "language": "ja", "legibility": "clear"}],
                    "visible_text": "渋谷",
                    "languages": [],
                    "translation_es": "Shibuya",
                    "relevance": 5,
                    "reason": "Cartel.",
                }
            ],
        )
    assert sources_yml.is_file()
