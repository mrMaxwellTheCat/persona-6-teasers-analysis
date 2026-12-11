from pathlib import Path

import pytest

from p6_pipeline.models import SourcesValidationError
from p6_pipeline.sources import (
    extract_video_key,
    format_trim_tag,
    load_sources,
    parse_timestamp,
)


def test_load_real_repo_sources_yml():
    repo_root = Path(__file__).parents[1]
    events = load_sources(repo_root / "sources.yml")
    assert len(events) == 3
    assert events[0].event_slug == "2026-06-07-xbox-games-showcase"
    assert len(events[0].sources) == 3
    assert events[0].sources[0].source_key == "yt-CL-q0HgfMOY__full"

    tga = events[1]
    assert tga.event_slug == "2026-12-11-the-game-awards-2026"
    assert tga.sources[0].start_raw == "2:10"
    assert tga.sources[0].start_seconds == 130.0
    assert tga.sources[0].end_seconds is None
    assert tga.sources[0].source_key == "yt-DxDmDGZkick__from-0h02m10s-to-end"


def test_parse_timestamp_formats_and_errors():
    assert parse_timestamp("2:10") == 130.0
    assert parse_timestamp("02:10.5") == 130.5
    assert parse_timestamp("1:02:10") == 3730.0
    assert parse_timestamp(45) == 45.0
    assert parse_timestamp("7.5") == 7.5

    for bad in ("2:75", "1:60:00", "-5", "", "abc", True, -1.0):
        with pytest.raises((ValueError, TypeError)):
            parse_timestamp(bad)


def test_extract_video_key_and_trim_changes_source_key():
    assert extract_video_key("https://www.youtube.com/watch?v=DxDmDGZkick") == "yt-DxDmDGZkick"
    assert extract_video_key("https://youtu.be/DxDmDGZkick?t=10") == "yt-DxDmDGZkick"
    assert extract_video_key("https://www.youtube.com/shorts/AbCdEfGhIjK") == "yt-AbCdEfGhIjK"
    generic = extract_video_key("https://example.com/teaser.mp4")
    assert generic.startswith("url-") and len(generic) == 16

    k1 = format_trim_tag(None, None)
    k2 = format_trim_tag(130.0, None)
    k3 = format_trim_tag(130.0, 200.0)
    assert len({k1, k2, k3}) == 3


def test_validation_reports_line_event_source_and_field(tmp_path: Path):
    bad_file = tmp_path / "sources.yml"
    bad_file.write_text(
        "- event: Demo Event\n"
        "  date: 2026/02/30\n"
        "  sources:\n"
        "    - link: https://www.youtube.com/watch?v=DxDmDGZkick\n"
        "      strat: 2:10\n"
        "      start: 2:75\n",
        encoding="utf-8",
    )
    with pytest.raises(SourcesValidationError) as exc_info:
        load_sources(bad_file)
    msg = str(exc_info.value)
    assert "línea 2" in msg and "campo 'date'" in msg
    assert "línea 5" in msg and "campo 'strat'" in msg
    assert "línea 6" in msg and "campo 'start'" in msg


def test_validation_rejects_start_ge_end_and_malformed_yaml(tmp_path: Path):
    inverted = tmp_path / "inv.yml"
    inverted.write_text(
        "- event: Show\n"
        "  date: 2026/06/07\n"
        "  sources:\n"
        "    - link: https://youtu.be/DxDmDGZkick\n"
        "      start: 3:00\n"
        "      end: 2:00\n",
        encoding="utf-8",
    )
    with pytest.raises(SourcesValidationError) as exc_info:
        load_sources(inverted)
    assert "campo 'end'" in str(exc_info.value)

    broken = tmp_path / "broken.yml"
    broken.write_text("- event: [unclosed\n", encoding="utf-8")
    with pytest.raises(SourcesValidationError) as exc_info2:
        load_sources(broken)
    assert "línea" in str(exc_info2.value)
