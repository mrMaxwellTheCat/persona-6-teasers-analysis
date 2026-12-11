from pathlib import Path

from p6_pipeline.models import SourceSpec
from p6_pipeline.state import (
    clear_duplicate_mark,
    frame_source_dir,
    is_step_complete,
    load_or_init_state,
    mark_source_duplicate,
    mark_source_error,
    mark_step_completed,
    mark_step_started,
    recover_interrupted_step,
    save_state,
    video_source_dir,
    write_json_atomic,
)


def _sample_source(source_key: str = "yt-abc12345678__full") -> SourceSpec:
    return SourceSpec(
        event_slug="2026-06-07-xbox-games-showcase",
        event_name="XBOX games showcase",
        event_date="2026/06/07",
        event_order=0,
        source_index=0,
        url="https://www.youtube.com/watch?v=abc12345678",
        start_raw=None,
        end_raw=None,
        start_seconds=None,
        end_seconds=None,
        video_key="yt-abc12345678",
        trim_tag="full",
        source_key=source_key,
        line=4,
    )


def test_state_step_skip_and_shared_video_cache(tmp_path: Path):
    src = _sample_source()
    vdir = video_source_dir(tmp_path, src.source_key)
    sdir = frame_source_dir(tmp_path, src.event_slug, src.source_key)
    state = load_or_init_state(tmp_path, src)

    assert not is_step_complete(state, "download", sdir, vdir)

    # Simula descarga completada en caché compartida
    vdir.mkdir(parents=True)
    (vdir / "video.mkv").write_bytes(b"fake-mkv")
    write_json_atomic(vdir / "download.json", {"source_key": src.source_key})

    # Incluso antes de marcar state.json, otro evento con el mismo source_key detecta caché
    assert is_step_complete(state, "download", sdir, vdir)

    mark_step_started(state, "extract")
    assert state["steps"]["extract"]["status"] == "in_progress"
    write_json_atomic(sdir / "frames_manifest.json", {"frames": []})
    mark_step_completed(state, "extract", "10 fotogramas")
    save_state(tmp_path, state)

    reloaded = load_or_init_state(tmp_path, src)
    assert is_step_complete(reloaded, "extract", sdir, vdir)


def test_recover_interrupted_extract_uses_gio_trash_not_unlink(tmp_path: Path, monkeypatch):
    src = _sample_source()
    vdir = video_source_dir(tmp_path, src.source_key)
    sdir = frame_source_dir(tmp_path, src.event_slug, src.source_key)
    raw = sdir / "raw"
    staging = raw / ".staging"
    staging.mkdir(parents=True)
    f1 = raw / "000001.avif"
    f2 = staging / "000002.avif"
    f1.write_bytes(b"a")
    f2.write_bytes(b"b")

    trashed: list[Path] = []

    def fake_trash(paths, batch_size=500):
        trashed.extend(Path(p) for p in paths)
        return len(trashed)

    monkeypatch.setattr("p6_pipeline.state.trash_paths", fake_trash)
    recover_interrupted_step("extract", sdir, vdir)
    assert set(trashed) == {f1, f2}


def test_duplicate_mark_and_clear_restores_pending(tmp_path: Path):
    src = _sample_source()
    state = load_or_init_state(tmp_path, src)
    mark_source_duplicate(state, "yt-winner__full", 0.96, "Mismo vídeo")
    assert state["status"] == "duplicate"
    assert state["steps"]["extract"]["status"] == "skipped_duplicate"

    clear_duplicate_mark(state)
    assert state["status"] == "in_progress"
    assert state["duplicate_of"] is None
    assert state["steps"]["extract"]["status"] == "pending"


def test_error_source_retries_failed_step_on_next_run(tmp_path: Path):
    src = _sample_source()
    state = load_or_init_state(tmp_path, src)
    mark_step_completed(state, "clean", "10 -> 9")
    mark_step_started(state, "enhance")
    mark_source_error(state, "enhance", "La mejora produjo 8 fotogramas de 9 esperados.")
    save_state(tmp_path, state)

    reloaded = load_or_init_state(tmp_path, src)
    assert reloaded["status"] == "in_progress"
    assert reloaded["error_step"] is None
    assert reloaded["error_message"] is None
    # in_progress, no pending: así run manda a la papelera los restos del intento fallido.
    assert reloaded["steps"]["enhance"]["status"] == "in_progress"
    assert reloaded["steps"]["clean"]["status"] == "completed"
