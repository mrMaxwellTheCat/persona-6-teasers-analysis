"""Interfaz CLI p6-pipeline y orquestador principal de preparación."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from p6_pipeline.event_dedup import (
    EventCandidate,
    compute_fingerprint,
    select_event_winners,
)
from p6_pipeline.frames import (
    clean_frames,
    dedup_frames,
    enhance_frames,
    extract_frames,
)
from p6_pipeline.media import download_source
from p6_pipeline.models import (
    DEFAULT_FINE,
    DEFAULT_QP,
    MOSAIC_COLS,
    MOSAIC_ROWS,
    STEP_NAMES,
    MediaError,
    MissingDependencyError,
    PipelineError,
    PreconditionError,
    SourcesValidationError,
)
from p6_pipeline.mosaics import build_mosaics
from p6_pipeline.pdf import build_pdf
from p6_pipeline.review import (
    collect_relevant,
    record_notes,
    record_triage,
    review_status,
)
from p6_pipeline.sources import load_sources
from p6_pipeline.state import (
    clear_duplicate_mark,
    frame_source_dir,
    is_step_complete,
    load_or_init_state,
    mark_source_duplicate,
    mark_source_error,
    mark_step_completed,
    mark_step_started,
    read_json,
    recover_interrupted_step,
    save_state,
    video_source_dir,
)
from p6_pipeline.trash import apply_low_priority, check_disk_space, check_system_tools
from p6_pipeline.ui import SummaryRow, create_reporter


def _repo_root() -> Path:
    return Path.cwd().resolve()


def _cmd_validate(args: argparse.Namespace) -> int:
    events = load_sources(Path(args.sources))
    if args.json:
        print(json.dumps([e.to_dict() for e in events], ensure_ascii=False, indent=2))
    else:
        total_sources = sum(len(e.sources) for e in events)
        print(f"sources.yml válido: {len(events)} eventos, {total_sources} fuentes.")
    return 0


def _cmd_run(args: argparse.Namespace) -> int:
    apply_low_priority()
    repo_root = _repo_root()

    missing = check_system_tools(require_gpu=True, require_typst=False)
    if missing:
        raise MissingDependencyError(missing)

    events = load_sources(Path(args.sources))
    total_sources = sum(len(e.sources) for e in events)
    reporter = create_reporter(no_color=args.no_color)
    reporter.start_run(len(events), total_sources)

    summary_rows: list[SummaryRow] = []
    any_error = False
    ready_count = 0

    for event in events:
        # Colapsar entradas con igual source_key dentro del mismo evento
        unique_sources = []
        seen_in_event: set[str] = set()
        for src in event.sources:
            if src.source_key in seen_in_event:
                summary_rows.append(
                    SummaryRow(
                        event.name,
                        src.source_key,
                        "DUPLICADA",
                        "-",
                        f"Entrada repetida de {src.source_key} en el mismo evento",
                    )
                )
                continue
            seen_in_event.add(src.source_key)
            unique_sources.append(src)

        reporter.start_event(event.name, event.date, len(unique_sources))
        states: dict[str, dict[str, Any]] = {}
        downloads: dict[str, dict[str, Any]] = {}
        fingerprints: dict[str, dict[str, Any]] = {}
        had_work: dict[str, bool] = {}

        # 1. Descargar todas las fuentes del evento primero
        for source in unique_sources:
            vdir = video_source_dir(repo_root, source.source_key)
            sdir = frame_source_dir(repo_root, source.event_slug, source.source_key)
            state = load_or_init_state(repo_root, source, qp=args.qp, fine=args.fine)
            states[source.source_key] = state
            had_work[source.source_key] = False

            ok_disk, free_gb = check_disk_space(repo_root, min_free_gb=args.min_free_gb)
            if not ok_disk:
                msg = f"Espacio insuficiente en disco ({free_gb:.2f} GiB libres, mínimo {args.min_free_gb:.1f} GiB)."
                mark_source_error(state, "download", msg)
                save_state(repo_root, state)
                reporter.source_event(event.name, source.source_key, "ERROR", msg)
                any_error = True
                continue

            if is_step_complete(state, "download", sdir, vdir):
                meta = read_json(vdir / "download.json")
                assert meta is not None
                downloads[source.source_key] = meta
                mark_step_completed(state, "download", f"caché {meta.get('width')}x{meta.get('height')}")
                save_state(repo_root, state)
                reporter.step_skipped(event.name, source.source_key, "download", "ya descargado")
            else:
                if state["steps"]["download"]["status"] == "in_progress":
                    recover_interrupted_step("download", sdir, vdir)
                mark_step_started(state, "download")
                save_state(repo_root, state)
                had_work[source.source_key] = True
                reporter.start_step(event.name, source.source_key, "download", total=100.0)
                try:
                    meta = download_source(
                        source=source,
                        video_dir=vdir,
                        repo_root=repo_root,
                        on_progress=reporter.update_step,
                    )
                    downloads[source.source_key] = meta
                    mark_step_completed(
                        state,
                        "download",
                        f"{meta['width']}x{meta['height']} · {meta['codec_name']}",
                    )
                    save_state(repo_root, state)
                    reporter.finish_step(f"{meta['width']}x{meta['height']} · {meta['codec_name']}")
                except (MediaError, OSError) as exc:
                    mark_source_error(state, "download", str(exc))
                    save_state(repo_root, state)
                    reporter.source_event(event.name, source.source_key, "ERROR", str(exc))
                    any_error = True

        # 2. Huellas visuales y deduplicado entre fuentes del mismo evento (FR-003a)
        downloaded_sources = [s for s in unique_sources if s.source_key in downloads]
        if len(downloaded_sources) >= 2:
            for source in downloaded_sources:
                vdir = video_source_dir(repo_root, source.source_key)
                sdir = frame_source_dir(repo_root, source.event_slug, source.source_key)
                state = states[source.source_key]
                fp_path = vdir / "fingerprint.json"
                if is_step_complete(state, "fingerprint", sdir, vdir):
                    fp = read_json(fp_path)
                    if fp is not None:
                        fingerprints[source.source_key] = fp
                        mark_step_completed(state, "fingerprint", "caché")
                        save_state(repo_root, state)
                        reporter.step_skipped(event.name, source.source_key, "fingerprint", "caché")
                        continue
                mark_step_started(state, "fingerprint")
                save_state(repo_root, state)
                had_work[source.source_key] = True
                reporter.start_step(event.name, source.source_key, "fingerprint", total=None)
                try:
                    meta = downloads[source.source_key]
                    fp = compute_fingerprint(
                        video_path=vdir / "video.mkv",
                        codec_name=meta["codec_name"],
                        source_key=source.source_key,
                        out_path=fp_path,
                    )
                    fingerprints[source.source_key] = fp
                    mark_step_completed(state, "fingerprint", f"{fp['frame_count']} s")
                    save_state(repo_root, state)
                    reporter.finish_step(f"{fp['frame_count']} s")
                except MediaError as exc:
                    mark_source_error(state, "fingerprint", str(exc))
                    save_state(repo_root, state)
                    reporter.source_event(event.name, source.source_key, "ERROR", str(exc))
                    any_error = True

            candidates = [
                EventCandidate(
                    source_key=s.source_key,
                    source_index=s.source_index,
                    video_bitrate_bps=int(downloads[s.source_key]["video_bitrate_bps"]),
                    width=int(downloads[s.source_key]["width"]),
                    height=int(downloads[s.source_key]["height"]),
                    fps=float(downloads[s.source_key]["fps"]),
                    fingerprint=fingerprints.get(s.source_key),
                )
                for s in downloaded_sources
                if states[s.source_key]["status"] != "error"
            ]
            dup_decisions = select_event_winners(candidates)
            for s in downloaded_sources:
                state = states[s.source_key]
                if state["status"] == "error":
                    continue
                if s.source_key in dup_decisions:
                    dec = dup_decisions[s.source_key]
                    mark_source_duplicate(state, dec.winner_key, dec.similarity, dec.reason)
                    save_state(repo_root, state)
                    reporter.source_event(event.name, s.source_key, "DUPLICADA", dec.reason)
                elif state["status"] == "duplicate":
                    clear_duplicate_mark(state)
                    save_state(repo_root, state)
        elif len(downloaded_sources) == 1:
            only = downloaded_sources[0]
            state = states[only.source_key]
            mark_step_completed(state, "fingerprint", "fuente única en evento")
            if state["status"] == "duplicate":
                clear_duplicate_mark(state)
            save_state(repo_root, state)

        # 3. Preparación de fotogramas de las fuentes activas
        for source in unique_sources:
            state = states[source.source_key]
            vdir = video_source_dir(repo_root, source.source_key)
            sdir = frame_source_dir(repo_root, source.event_slug, source.source_key)

            if state["status"] == "error":
                summary_rows.append(
                    SummaryRow(
                        event.name,
                        source.source_key,
                        "ERROR",
                        "-",
                        str(state.get("error_message") or ""),
                    )
                )
                continue
            if state["status"] == "duplicate":
                summary_rows.append(
                    SummaryRow(
                        event.name,
                        source.source_key,
                        "DUPLICADA",
                        "-",
                        str(state.get("duplicate_reason") or ""),
                    )
                )
                continue

            meta = downloads[source.source_key]
            video_path = vdir / "video.mkv"

            try:
                # extract
                if is_step_complete(state, "extract", sdir, vdir):
                    reporter.step_skipped(event.name, source.source_key, "extract", "ya extraído")
                else:
                    if state["steps"]["extract"]["status"] == "in_progress":
                        recover_interrupted_step("extract", sdir, vdir)
                    mark_step_started(state, "extract")
                    save_state(repo_root, state)
                    had_work[source.source_key] = True
                    reporter.start_step(event.name, source.source_key, "extract", total=None)
                    manifest = extract_frames(
                        video_path=video_path,
                        download_meta=meta,
                        source_dir=sdir,
                        event_slug=source.event_slug,
                        qp=args.qp,
                        on_progress=lambda d, t: reporter.update_step(d, t),
                    )
                    state["counts"]["extracted"] = len(manifest["frames"])
                    mark_step_completed(state, "extract", f"{len(manifest['frames'])} fotogramas")
                    save_state(repo_root, state)
                    reporter.finish_step(f"{len(manifest['frames'])} fotogramas")

                # dedup
                if is_step_complete(state, "dedup", sdir, vdir):
                    reporter.step_skipped(event.name, source.source_key, "dedup", "ya deduplicado")
                else:
                    mark_step_started(state, "dedup")
                    save_state(repo_root, state)
                    had_work[source.source_key] = True
                    reporter.start_step(event.name, source.source_key, "dedup", total=None)
                    before, after = dedup_frames(
                        video_path=video_path,
                        download_meta=meta,
                        source_dir=sdir,
                        qp=args.qp,
                        fine=args.fine,
                        on_progress=lambda d, t: reporter.update_step(d, t),
                    )
                    state["counts"]["after_dedup"] = after
                    mark_step_completed(state, "dedup", f"{before} -> {after}")
                    save_state(repo_root, state)
                    reporter.finish_step(f"{before} -> {after}")

                # clean
                if is_step_complete(state, "clean", sdir, vdir):
                    reporter.step_skipped(event.name, source.source_key, "clean", "ya limpio")
                else:
                    mark_step_started(state, "clean")
                    save_state(repo_root, state)
                    had_work[source.source_key] = True
                    reporter.start_step(event.name, source.source_key, "clean", total=None)
                    before, after = clean_frames(
                        download_meta=meta,
                        source_dir=sdir,
                        on_progress=lambda d, t: reporter.update_step(d, t),
                    )
                    state["counts"]["after_clean"] = after
                    mark_step_completed(state, "clean", f"{before} -> {after}")
                    save_state(repo_root, state)
                    reporter.finish_step(f"{before} -> {after}")

                # enhance
                if is_step_complete(state, "enhance", sdir, vdir):
                    reporter.step_skipped(event.name, source.source_key, "enhance", "ya mejorado")
                else:
                    if state["steps"]["enhance"]["status"] == "in_progress":
                        recover_interrupted_step("enhance", sdir, vdir)
                    mark_step_started(state, "enhance")
                    save_state(repo_root, state)
                    had_work[source.source_key] = True
                    reporter.start_step(event.name, source.source_key, "enhance", total=None)
                    enhanced_count = enhance_frames(
                        download_meta=meta,
                        source_dir=sdir,
                        qp=args.qp,
                        on_progress=lambda d, t: reporter.update_step(d, t),
                    )
                    state["counts"]["prepared"] = enhanced_count
                    mark_step_completed(state, "enhance", f"{enhanced_count} mejorados")
                    save_state(repo_root, state)
                    reporter.finish_step(f"{enhanced_count} mejorados")

                # mosaics
                if is_step_complete(state, "mosaics", sdir, vdir):
                    reporter.step_skipped(event.name, source.source_key, "mosaics", "ya generados")
                else:
                    if state["steps"]["mosaics"]["status"] == "in_progress":
                        recover_interrupted_step("mosaics", sdir, vdir)
                    mark_step_started(state, "mosaics")
                    save_state(repo_root, state)
                    had_work[source.source_key] = True
                    reporter.start_step(event.name, source.source_key, "mosaics", total=None)
                    m_idx = build_mosaics(
                        source_dir=sdir,
                        repo_root=repo_root,
                        on_progress=lambda d, t: reporter.update_step(d, t),
                    )
                    state["counts"]["mosaics"] = len(m_idx["mosaics"])
                    mark_step_completed(state, "mosaics", f"{len(m_idx['mosaics'])} mosaicos")
                    save_state(repo_root, state)
                    reporter.finish_step(f"{len(m_idx['mosaics'])} mosaicos")

                state["status"] = "ready"
                save_state(repo_root, state)
                ready_count += 1
                row_status = "LISTA" if had_work[source.source_key] else "SALTADA"
                extracted = state["counts"].get("extracted", 0)
                prepared = state["counts"].get("prepared", 0)
                summary_rows.append(
                    SummaryRow(
                        event.name,
                        source.source_key,
                        row_status,
                        f"{extracted} -> {prepared}",
                        meta.get("title") or source.source_key,
                    )
                )
            except (MediaError, PreconditionError, OSError) as exc:
                failed_step = next(
                    (s for s in STEP_NAMES if state["steps"][s]["status"] == "in_progress"),
                    "extract",
                )
                mark_source_error(state, failed_step, str(exc))
                save_state(repo_root, state)
                reporter.source_event(event.name, source.source_key, "ERROR", str(exc))
                summary_rows.append(
                    SummaryRow(event.name, source.source_key, "ERROR", "-", str(exc))
                )
                any_error = True

    reporter.finish_run(summary_rows, ready_count=ready_count)
    return 1 if any_error else 0


def _cmd_review_status(args: argparse.Namespace) -> int:
    result = review_status(
        repo_root=_repo_root(),
        sources_path=Path(args.sources),
        batch_mosaics=args.batch_mosaics,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"Listas: {len(result['ready_sources'])} | "
            f"Incompletas: {len(result['incomplete_sources'])} | "
            f"Duplicadas: {len(result['duplicate_sources'])} | "
            f"Errores: {len(result['error_sources'])}"
        )
    return 0


def _cmd_build_mosaics(args: argparse.Namespace) -> int:
    repo_root = _repo_root()
    sdir = frame_source_dir(repo_root, args.event, args.source)
    state = read_json(sdir / "state.json")
    if state is None or state["steps"].get("enhance", {}).get("status") != "completed":
        raise PreconditionError(
            "El paso 'enhance' no está completo para esta fuente. Ejecuta ./RUNME.sh primero."
        )
    index = build_mosaics(
        source_dir=sdir,
        repo_root=repo_root,
        cols=args.cols,
        rows=args.rows,
        force=args.force,
    )
    print(json.dumps(index, ensure_ascii=False, indent=2))
    return 0


def _cmd_record_triage(args: argparse.Namespace) -> int:
    raw = Path(args.input).read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SourcesValidationError([f"JSON de triaje mal formado: {exc}"]) from exc
    result = record_triage(
        repo_root=_repo_root(),
        event_slug=args.event,
        source_key=args.source,
        payload=payload,
        candidate_batch_size=args.candidate_batch_size,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"No candidatos guardados: {result['recorded_non_candidates']} | "
            f"Candidatos exportados a PNG: {result['exported_candidates']}"
        )
    return 0


def _cmd_record_notes(args: argparse.Namespace) -> int:
    raw = Path(args.input).read_text(encoding="utf-8")
    try:
        payload = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise SourcesValidationError([f"JSON de notas mal formado: {exc}"]) from exc
    result = record_notes(
        repo_root=_repo_root(),
        event_slug=args.event,
        source_key=args.source,
        payload=payload,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"Notas guardadas: {result['recorded_notes']} | "
            f"Cobertura: {result['coverage_pct']}% ({result['reviewed_count']}/{result['reviewed_count'] + result['pending_count']})"
        )
    return 0


def _cmd_collect_relevant(args: argparse.Namespace) -> int:
    result = collect_relevant(
        repo_root=_repo_root(),
        sources_path=Path(args.sources),
        min_relevance=args.min_relevance,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(
            f"Relevantes (>= {result['min_relevance']}): "
            f"{result['copied_count']} copiados, {result['skipped_count']} ya existentes."
        )
    return 0


def _cmd_build_pdf(args: argparse.Namespace) -> int:
    repo_root = _repo_root()
    out = Path(args.output)
    if not out.is_absolute():
        out = repo_root / out
    result = build_pdf(
        repo_root=repo_root,
        sources_path=Path(args.sources),
        output_pdf=out,
        min_relevance=args.min_relevance,
    )
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print(f"PDF generado en {result['output_pdf']} ({result['slide_count']} diapositivas).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="p6-pipeline",
        description="Pipeline de preparación, revisión y presentación PDF de teasers de Persona 6.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_val = sub.add_parser("validate", help="Valida sources.yml sin descargar nada.")
    p_val.add_argument("--sources", default="sources.yml")
    p_val.add_argument("--json", action="store_true")
    p_val.set_defaults(func=_cmd_validate)

    p_run = sub.add_parser("run", help="Prepara todos los vídeos de sources.yml en GPU.")
    p_run.add_argument("--sources", default="sources.yml")
    p_run.add_argument("--qp", type=int, default=DEFAULT_QP)
    p_run.add_argument("--fine", type=float, default=DEFAULT_FINE)
    p_run.add_argument("--min-free-gb", type=float, default=2.0)
    p_run.add_argument("--no-color", action="store_true")
    p_run.set_defaults(func=_cmd_run)

    p_stat = sub.add_parser("review-status", help="Muestra fuentes listas y fotogramas pendientes.")
    p_stat.add_argument("--sources", default="sources.yml")
    p_stat.add_argument("--batch-mosaics", type=int, default=3)
    p_stat.add_argument("--json", action="store_true")
    p_stat.set_defaults(func=_cmd_review_status)

    p_mos = sub.add_parser("build-mosaics", help="Genera o regenera mosaicos WebP de una fuente.")
    p_mos.add_argument("--event", required=True)
    p_mos.add_argument("--source", required=True)
    p_mos.add_argument("--cols", type=int, default=MOSAIC_COLS)
    p_mos.add_argument("--rows", type=int, default=MOSAIC_ROWS)
    p_mos.add_argument("--force", action="store_true")
    p_mos.set_defaults(func=_cmd_build_mosaics)

    p_tri = sub.add_parser("record-triage", help="Registra Pasada 1 y exporta candidatos PNG.")
    p_tri.add_argument("--event", required=True)
    p_tri.add_argument("--source", required=True)
    p_tri.add_argument("--input", required=True)
    p_tri.add_argument("--candidate-batch-size", type=int, default=6)
    p_tri.add_argument("--json", action="store_true")
    p_tri.set_defaults(func=_cmd_record_triage)

    p_not = sub.add_parser("record-notes", help="Valida y guarda notas de Pasada 2.")
    p_not.add_argument("--event", required=True)
    p_not.add_argument("--source", required=True)
    p_not.add_argument("--input", required=True)
    p_not.add_argument("--json", action="store_true")
    p_not.set_defaults(func=_cmd_record_notes)

    p_col = sub.add_parser("collect-relevant", help="Copia fotogramas relevantes a relevant/.")
    p_col.add_argument("--sources", default="sources.yml")
    p_col.add_argument("--min-relevance", type=int, default=4)
    p_col.add_argument("--json", action="store_true")
    p_col.set_defaults(func=_cmd_collect_relevant)

    p_pdf = sub.add_parser("build-pdf", help="Compila la presentación PDF 16:9 con Typst.")
    p_pdf.add_argument("--sources", default="sources.yml")
    p_pdf.add_argument("--min-relevance", type=int, default=4)
    p_pdf.add_argument("--output", default="analysis/persona-6-analysis.pdf")
    p_pdf.add_argument("--json", action="store_true")
    p_pdf.set_defaults(func=_cmd_build_pdf)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except SourcesValidationError as exc:
        print(f"Error de validación:\n{exc}", file=sys.stderr)
        return 2
    except MissingDependencyError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 3
    except PreconditionError as exc:
        print(f"Error de precondición: {exc}", file=sys.stderr)
        return 4
    except PipelineError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
