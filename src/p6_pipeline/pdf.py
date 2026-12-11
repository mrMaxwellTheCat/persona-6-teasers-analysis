"""Generación de presentación Typst 16:9 y compilación a PDF."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from p6_pipeline.frames import format_filename_hms
from p6_pipeline.models import MissingDependencyError, PipelineError
from p6_pipeline.mosaics import export_candidate_png
from p6_pipeline.sources import load_sources
from p6_pipeline.state import (
    frame_source_dir,
    notes_file_path,
    read_json,
    relevant_source_dir,
    utc_now_iso,
)

TYPST_ESCAPE_CHARS = ("\\", "#", "$", "@", "*", "_", "[", "]", "<", ">", "`")


def escape_typst(text: str) -> str:
    """Escapa caracteres especiales de marcado Typst conservando Unicode y CJK."""
    out = text
    for ch in TYPST_ESCAPE_CHARS:
        out = out.replace(ch, f"\\{ch}")
    return out


def escape_typst_str(text: str) -> str:
    """Escapa una cadena literal entre comillas dobles de Typst."""
    return text.replace("\\", "\\\\").replace('"', '\\"')


@dataclass(frozen=True)
class SlideItem:
    """Diapositiva ordenada para un fotograma relevante."""

    event_name: str
    event_date: str
    event_slug: str
    event_order: int
    source_key: str
    source_order: int
    video_title: str
    frame_id: str
    timestamp_seconds: float
    timestamp_hms: str
    image_rel_path: str
    description: str
    visible_text: str | None
    languages: tuple[str, ...]
    translation_es: str | None
    relevance: int
    reason: str


def collect_slides(
    repo_root: Path,
    sources_path: Path,
    min_relevance: int = 4,
) -> tuple[list[SlideItem], dict[str, list[str]], int]:
    """Recopila y ordena diapositivas relevantes excluyendo fuentes duplicadas."""
    events = load_sources(sources_path)
    slides: list[SlideItem] = []
    event_duplicates: dict[str, list[str]] = {}
    total_reviewed_frames = 0

    build_img_dir = repo_root / "analysis" / ".build" / "images"

    for event in events:
        for source in event.sources:
            source_dir = frame_source_dir(repo_root, source.event_slug, source.source_key)
            state = read_json(source_dir / "state.json")
            if state is not None and state.get("status") == "duplicate":
                event_duplicates.setdefault(source.event_slug, []).append(
                    f"{source.source_key} (duplicada de {state.get('duplicate_of')})"
                )
                continue

            reg = read_json(notes_file_path(repo_root, source.event_slug, source.source_key))
            if reg is None:
                continue

            notes = reg.get("notes", {})
            total_reviewed_frames += len(notes)
            video_title = str(reg.get("video_title") or source.source_key)
            prepared_dir = source_dir / "prepared"
            rel_dir = relevant_source_dir(repo_root, source.event_slug, source.source_key)

            for fid, note in notes.items():
                if note.get("status") != "reviewed_candidate":
                    continue
                rel_score = int(note.get("relevance") or 0)
                if rel_score < min_relevance:
                    continue

                ts_sec = float(note.get("timestamp_seconds") or 0.0)
                ts_tag = format_filename_hms(ts_sec)
                rel_png = rel_dir / f"{fid}_{ts_tag}.png"
                if rel_png.is_file() and rel_png.stat().st_size > 0:
                    img_path = rel_png
                else:
                    src_avif = prepared_dir / f"{fid}.avif"
                    if not src_avif.is_file():
                        continue
                    img_path = export_candidate_png(
                        src_avif,
                        build_img_dir / source.event_slug / source.source_key / f"{fid}.png",
                    )

                visible_text = note.get("visible_text")
                translation_es = note.get("translation_es")
                slides.append(
                    SlideItem(
                        event_name=event.name,
                        event_date=event.date,
                        event_slug=source.event_slug,
                        event_order=event.order_index,
                        source_key=source.source_key,
                        source_order=source.source_index,
                        video_title=video_title,
                        frame_id=fid,
                        timestamp_seconds=ts_sec,
                        timestamp_hms=str(note.get("timestamp_hms") or "00:00"),
                        image_rel_path="/" + img_path.relative_to(repo_root).as_posix(),
                        description=str(note.get("description") or "").strip(),
                        visible_text=visible_text.strip() if isinstance(visible_text, str) and visible_text.strip() else None,
                        languages=tuple(note.get("languages") or []),
                        translation_es=translation_es.strip() if isinstance(translation_es, str) and translation_es.strip() else None,
                        relevance=rel_score,
                        reason=str(note.get("reason") or "").strip(),
                    )
                )

    slides.sort(
        key=lambda s: (
            s.event_date,
            s.event_order,
            s.source_order,
            s.timestamp_seconds,
            s.frame_id,
        )
    )
    return slides, event_duplicates, total_reviewed_frames


def render_typst_document(
    slides: list[SlideItem],
    event_duplicates: dict[str, list[str]],
    total_reviewed_frames: int,
    min_relevance: int = 4,
) -> str:
    """Genera el código fuente Typst 16:9 omitiendo apartados de texto vacíos."""
    unique_events: list[tuple[str, str, str]] = []
    seen_ev: set[str] = set()
    for s in slides:
        if s.event_slug not in seen_ev:
            seen_ev.add(s.event_slug)
            unique_events.append((s.event_slug, s.event_name, s.event_date))

    lines: list[str] = [
        '#set page(paper: "presentation-16-9", margin: 11mm, fill: rgb("#0f1419"))',
        '#set text(font: ("Adwaita Sans", "Noto Sans CJK JP", "DejaVu Sans"), size: 10pt, fill: rgb("#f1f5f9"))',
        "",
        "#align(left + horizon)[",
        '  #text(size: 11pt, fill: rgb("#22c55e"), weight: "bold")[ANÁLISIS FOTOGRAMA A FOTOGRAMA]',
        "  #v(4mm)",
        '  #text(size: 30pt, weight: "bold")[Persona 6: hallazgos relevantes]',
        "  #v(6mm)",
        (
            f'  #text(size: 12pt, fill: rgb("#cbd5e1"))[Eventos: {len(unique_events)} · '
            f"Fotogramas relevantes (nota >= {min_relevance}/5): {len(slides)} · "
            f"Fotogramas revisados: {total_reviewed_frames}]"
        ),
        "  #v(3mm)",
        f'  #text(size: 9.5pt, fill: rgb("#94a3b8"))[Generado: {escape_typst(utc_now_iso())}]',
        "]",
    ]

    if not slides:
        lines.extend(
            [
                "#pagebreak()",
                "#align(center + horizon)[",
                '  #text(size: 16pt, fill: rgb("#cbd5e1"))[No hay fotogramas relevantes con el umbral indicado.]',
                "]",
            ]
        )
        return "\n".join(lines) + "\n"

    current_event_slug: str | None = None
    for slide in slides:
        if slide.event_slug != current_event_slug:
            current_event_slug = slide.event_slug
            dups = event_duplicates.get(slide.event_slug, [])
            event_slide_count = sum(1 for s in slides if s.event_slug == slide.event_slug)
            lines.extend(
                [
                    "#pagebreak()",
                    "#align(left + horizon)[",
                    f'  #text(size: 11pt, fill: rgb("#22c55e"), weight: "bold")[{escape_typst(slide.event_date)}]',
                    "  #v(3mm)",
                    f'  #text(size: 26pt, weight: "bold")[{escape_typst(slide.event_name)}]',
                    "  #v(4mm)",
                    f'  #text(size: 12pt, fill: rgb("#cbd5e1"))[{event_slide_count} fotogramas relevantes]',
                ]
            )
            if dups:
                dup_text = escape_typst(", ".join(dups))
                lines.append("  #v(3mm)")
                lines.append(
                    f'  #text(size: 9.5pt, fill: rgb("#94a3b8"))[Fuentes duplicadas excluidas: {dup_text}]'
                )
            lines.append("]")

        lines.extend(
            [
                "#pagebreak()",
                "#grid(",
                "  columns: (61%, 39%),",
                "  gutter: 6mm,",
                "  [",
                '    #box(width: 100%, height: 145mm, fill: rgb("#090d11"), radius: 3pt, inset: 2mm)[',
                "      #align(center + horizon)[",
                f'        #image("{escape_typst_str(slide.image_rel_path)}", width: 100%, height: 100%, fit: "contain")',
                "      ]",
                "    ]",
                "  ],",
                "  [",
                f'    #text(size: 8.5pt, fill: rgb("#22c55e"), weight: "bold")[{escape_typst(slide.event_name)} · {escape_typst(slide.event_date)}]',
                "    #v(1.5mm)",
                f'    #text(size: 11pt, weight: "bold")[{escape_typst(slide.video_title)}]',
                "    #v(1.5mm)",
                f'    #text(size: 9pt, fill: rgb("#94a3b8"))[Tiempo: {escape_typst(slide.timestamp_hms)} · Fotograma \\#{escape_typst(slide.frame_id)} · Nota: {slide.relevance}/5]',
                '    #line(length: 100%, stroke: 0.5pt + rgb("#334155"))',
                "    #v(2.5mm)",
                '    #text(size: 9pt, fill: rgb("#22c55e"), weight: "bold")[Qué se ve]',
                "    #v(1mm)",
                f"    #text(size: 9.5pt)[{escape_typst(slide.description)}]",
            ]
        )

        if slide.visible_text:
            langs_tag = f" ({', '.join(slide.languages)})" if slide.languages else ""
            lines.extend(
                [
                    "    #v(3mm)",
                    f'    #text(size: 9pt, fill: rgb("#22c55e"), weight: "bold")[Texto visible{escape_typst(langs_tag)}]',
                    "    #v(1mm)",
                    '    #box(width: 100%, fill: rgb("#16202a"), inset: 2.5mm, radius: 2pt)[',
                    f"      #text(size: 9.5pt)[{escape_typst(slide.visible_text)}]",
                    "    ]",
                ]
            )

        if slide.translation_es:
            lines.extend(
                [
                    "    #v(3mm)",
                    '    #text(size: 9pt, fill: rgb("#22c55e"), weight: "bold")[Traducción]',
                    "    #v(1mm)",
                    f"    #text(size: 9.5pt)[{escape_typst(slide.translation_es)}]",
                ]
            )

        lines.extend(
            [
                "    #v(3mm)",
                '    #text(size: 9pt, fill: rgb("#22c55e"), weight: "bold")[Motivo]',
                "    #v(1mm)",
                f'    #text(size: 9pt, fill: rgb("#cbd5e1"))[{escape_typst(slide.reason)}]',
                "  ],",
                ")",
            ]
        )

    return "\n".join(lines) + "\n"


def build_pdf(
    repo_root: Path,
    sources_path: Path,
    output_pdf: Path,
    min_relevance: int = 4,
) -> dict[str, Any]:
    """Genera presentation.typ y compila el PDF con typst compile."""
    if shutil.which("typst") is None:
        raise MissingDependencyError(["typst"])

    slides, event_duplicates, total_reviewed = collect_slides(
        repo_root=repo_root,
        sources_path=sources_path,
        min_relevance=min_relevance,
    )
    typ_source = render_typst_document(
        slides=slides,
        event_duplicates=event_duplicates,
        total_reviewed_frames=total_reviewed,
        min_relevance=min_relevance,
    )

    build_dir = repo_root / "analysis" / ".build"
    build_dir.mkdir(parents=True, exist_ok=True)
    typ_path = build_dir / "presentation.typ"
    typ_path.write_text(typ_source, encoding="utf-8")

    output_pdf.parent.mkdir(parents=True, exist_ok=True)
    res = subprocess.run(
        [
            "typst",
            "compile",
            "--root",
            str(repo_root.resolve()),
            str(typ_path),
            str(output_pdf),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0:
        raise PipelineError(f"typst compile falló: {res.stderr.strip()}")

    by_event: dict[str, int] = {}
    for s in slides:
        by_event[s.event_name] = by_event.get(s.event_name, 0) + 1

    return {
        "output_pdf": str(output_pdf.relative_to(repo_root))
        if output_pdf.is_relative_to(repo_root)
        else str(output_pdf),
        "typ_path": str(typ_path.relative_to(repo_root)),
        "slide_count": len(slides),
        "by_event": by_event,
        "min_relevance": min_relevance,
    }
