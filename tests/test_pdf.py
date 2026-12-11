import shutil
from pathlib import Path

from PIL import Image

from p6_pipeline.pdf import (
    build_pdf,
    collect_slides,
    escape_typst,
    render_typst_document,
)
from p6_pipeline.state import (
    frame_source_dir,
    notes_file_path,
    relevant_source_dir,
    write_json_atomic,
)


def _seed_pdf_fixture(tmp_path: Path) -> Path:
    sources_yml = tmp_path / "sources.yml"
    # Intencionalmente diciembre antes que junio para probar ordenación por fecha
    sources_yml.write_text(
        "- event: Evento Diciembre\n"
        "  date: 2026/12/11\n"
        "  sources:\n"
        "    - https://www.youtube.com/watch?v=DecVid12345\n"
        "- event: Evento Junio\n"
        "  date: 2026/06/07\n"
        "  sources:\n"
        "    - https://www.youtube.com/watch?v=JunVid12345\n"
        "    - https://www.youtube.com/watch?v=JunDup12345\n",
        encoding="utf-8",
    )

    # Marcar JunDup12345 como duplicada para confirmar exclusión
    dup_dir = frame_source_dir(tmp_path, "2026-06-07-evento-junio", "yt-JunDup12345__full")
    write_json_atomic(
        dup_dir / "state.json",
        {
            "status": "duplicate",
            "duplicate_of": "yt-JunVid12345__full",
            "duplicate_reason": "menor bitrate",
        },
    )

    # Crear PNG relevantes para ambos eventos activos
    r_jun = relevant_source_dir(tmp_path, "2026-06-07-evento-junio", "yt-JunVid12345__full")
    r_jun.mkdir(parents=True)
    Image.new("RGB", (160, 90), (20, 120, 60)).save(r_jun / "000010_0h00m30s.png")

    r_dec = relevant_source_dir(tmp_path, "2026-12-11-evento-diciembre", "yt-DecVid12345__full")
    r_dec.mkdir(parents=True)
    Image.new("RGB", (160, 90), (40, 40, 120)).save(r_dec / "000005_0h00m15s.png")

    # Notas de junio: CON texto japonés y traducción
    write_json_atomic(
        notes_file_path(tmp_path, "2026-06-07-evento-junio", "yt-JunVid12345__full"),
        {
            "schema_version": 1,
            "event_name": "Evento Junio",
            "event_date": "2026/06/07",
            "event_slug": "2026-06-07-evento-junio",
            "source_key": "yt-JunVid12345__full",
            "url": "https://www.youtube.com/watch?v=JunVid12345",
            "video_title": "Tráiler Junio [4K]",
            "prepared_frame_count": 2,
            "notes": {
                "000010": {
                    "frame_id": "000010",
                    "source_key": "yt-JunVid12345__full",
                    "timestamp_seconds": 30.0,
                    "timestamp_hms": "00:30",
                    "status": "reviewed_candidate",
                    "description": "Cartel luminoso verde con nombre de estación.",
                    "text_items": [{"text": "渋谷駅", "language": "ja", "legibility": "clear"}],
                    "visible_text": "渋谷駅",
                    "languages": ["ja"],
                    "translation_es": "Estación de Shibuya",
                    "relevance": 5,
                    "reason": "Nombre de lugar real.",
                    "reviewed_at": "2026-12-11T00:00:00Z",
                }
            },
            "updated_at": "2026-12-11T00:00:00Z",
        },
    )

    # Notas de diciembre: SIN texto visible (debe omitir bloques Texto visible y Traducción)
    write_json_atomic(
        notes_file_path(tmp_path, "2026-12-11-evento-diciembre", "yt-DecVid12345__full"),
        {
            "schema_version": 1,
            "event_name": "Evento Diciembre",
            "event_date": "2026/12/11",
            "event_slug": "2026-12-11-evento-diciembre",
            "source_key": "yt-DecVid12345__full",
            "url": "https://www.youtube.com/watch?v=DecVid12345",
            "video_title": "Teaser TGA",
            "prepared_frame_count": 1,
            "notes": {
                "000005": {
                    "frame_id": "000005",
                    "source_key": "yt-DecVid12345__full",
                    "timestamp_seconds": 15.0,
                    "timestamp_hms": "00:15",
                    "status": "reviewed_candidate",
                    "description": "Protagonista caminando bajo lluvia.",
                    "text_items": [],
                    "visible_text": None,
                    "languages": [],
                    "translation_es": None,
                    "relevance": 4,
                    "reason": "Diseño de personaje principal.",
                    "reviewed_at": "2026-12-11T00:00:00Z",
                }
            },
            "updated_at": "2026-12-11T00:00:00Z",
        },
    )
    return sources_yml


def test_typst_ordering_omits_empty_text_blocks_and_compiles_pdf(tmp_path: Path):
    sources_yml = _seed_pdf_fixture(tmp_path)
    slides, dups, total = collect_slides(tmp_path, sources_yml, min_relevance=4)

    assert len(slides) == 2
    assert total == 2
    # Orden por fecha: primero junio, luego diciembre
    assert slides[0].event_date == "2026/06/07"
    assert slides[1].event_date == "2026/12/11"
    assert "2026-06-07-evento-junio" in dups

    typ = render_typst_document(slides, dups, total, min_relevance=4)
    # Solo la diapositiva de junio debe tener Texto visible y Traducción (1 vez cada uno)
    assert typ.count("[Texto visible") == 1
    assert typ.count("[Traducción]") == 1
    assert "渋谷駅" in typ
    assert "Estación de Shibuya" in typ
    assert "\\[4K\\]" in escape_typst("[4K]")

    if shutil.which("typst") is not None:
        out_pdf = tmp_path / "analysis" / "persona-6-analysis.pdf"
        res = build_pdf(tmp_path, sources_yml, out_pdf, min_relevance=4)
        assert res["slide_count"] == 2
        assert out_pdf.is_file()
        assert out_pdf.read_bytes().startswith(b"%PDF-")
