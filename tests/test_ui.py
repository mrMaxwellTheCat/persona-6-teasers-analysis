import io
from pathlib import Path

from p6_pipeline.cli import main
from p6_pipeline.ui import PlainReporter, SummaryRow, create_reporter


def test_plain_reporter_emits_no_ansi_or_carriage_returns():
    buf = io.StringIO()
    reporter = create_reporter(no_color=False, stream=buf)
    assert isinstance(reporter, PlainReporter)

    reporter.start_run(1, 2)
    reporter.start_event("XBOX games showcase", "2026/06/07", 2)
    reporter.step_skipped("XBOX games showcase", "yt-abc__full", "download", "ya descargado")
    reporter.start_step("XBOX games showcase", "yt-abc__full", "extract", total=10)
    reporter.update_step(5, 10)
    reporter.finish_step("10 fotogramas")
    reporter.finish_run(
        [SummaryRow("XBOX games showcase", "yt-abc__full", "LISTA", "10 -> 4", "ok")],
        ready_count=1,
    )

    output = buf.getvalue()
    assert "\x1b" not in output
    assert "\r" not in output
    assert "SALTADO" in output
    assert "LISTA" in output
    assert "p6-frame-review" in output


def test_cli_validate_exit_codes(tmp_path: Path):
    repo_sources = Path(__file__).parents[1] / "sources.yml"
    assert main(["validate", "--sources", str(repo_sources)]) == 0

    bad = tmp_path / "bad.yml"
    bad.write_text("- event: X\n  date: bad\n  sources: []\n", encoding="utf-8")
    assert main(["validate", "--sources", str(bad)]) == 2
