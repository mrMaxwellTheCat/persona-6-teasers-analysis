"""Modelos de datos, constantes y excepciones del pipeline."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SCHEMA_VERSION = 1

STEP_NAMES: tuple[str, ...] = (
    "download",
    "fingerprint",
    "extract",
    "dedup",
    "clean",
    "enhance",
    "mosaics",
)

DEFAULT_QP = 40
DEFAULT_FINE = 5.0
COARSE_RATIO = 0.3
WINDOW = 8

CLEAN_STD_MAX = 3.0
CLEAN_RANGE_MAX = 12.0

NLMEANS_S = 1.5
NLMEANS_P = 5
NLMEANS_R = 9
UNSHARP_LX = 3
UNSHARP_LY = 3
UNSHARP_LA = 0.4

MOSAIC_COLS = 4
MOSAIC_ROWS = 4
MOSAIC_TILE_W = 480
MOSAIC_TILE_H = 270

TONEMAP_FILTER = (
    "format=p010,hwupload,"
    "tonemap_opencl=tonemap=hable:transfer=bt709:matrix=bt709:primaries=bt709:"
    "range=pc:format=nv12,hwdownload,format=nv12"
)

VALID_LEGIBILITY: frozenset[str] = frozenset({"clear", "partial", "uncertain"})
VALID_SOURCE_STATUSES: frozenset[str] = frozenset(
    {"pending", "in_progress", "ready", "duplicate", "error"}
)
VALID_STEP_STATUSES: frozenset[str] = frozenset(
    {"pending", "in_progress", "completed", "skipped_duplicate", "error"}
)


def default_pipeline_params(qp: int = DEFAULT_QP, fine: float = DEFAULT_FINE) -> dict[str, Any]:
    """Devuelve los parámetros de referencia registrados en state.json."""
    return {
        "qp": qp,
        "fine": fine,
        "coarse_ratio": COARSE_RATIO,
        "window": WINDOW,
        "nlmeans_s": NLMEANS_S,
        "unsharp_la": UNSHARP_LA,
        "clean_std_max": CLEAN_STD_MAX,
        "clean_range_max": CLEAN_RANGE_MAX,
    }


@dataclass(frozen=True)
class SourceSpec:
    """Fuente individual validada desde sources.yml."""

    event_slug: str
    event_name: str
    event_date: str
    event_order: int
    source_index: int
    url: str
    start_raw: str | None
    end_raw: str | None
    start_seconds: float | None
    end_seconds: float | None
    video_key: str
    trim_tag: str
    source_key: str
    line: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "event_slug": self.event_slug,
            "source_index": self.source_index,
            "url": self.url,
            "start_raw": self.start_raw,
            "end_raw": self.end_raw,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "video_key": self.video_key,
            "trim_tag": self.trim_tag,
            "source_key": self.source_key,
            "line": self.line,
        }


@dataclass(frozen=True)
class EventSpec:
    """Evento validado desde sources.yml con sus fuentes."""

    name: str
    date: str
    event_slug: str
    order_index: int
    line: int
    sources: tuple[SourceSpec, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "event": self.name,
            "date": self.date,
            "event_slug": self.event_slug,
            "order_index": self.order_index,
            "line": self.line,
            "sources": [s.to_dict() for s in self.sources],
        }


@dataclass(frozen=True)
class ValidationIssue:
    """Error individual de validación con ubicación exacta en sources.yml."""

    line: int | None
    event_name: str | None
    source_index: int | None
    field_name: str | None
    message: str

    def format_line(self) -> str:
        parts: list[str] = []
        if self.line is not None:
            parts.append(f"línea {self.line}")
        if self.event_name is not None:
            parts.append(f"evento '{self.event_name}'")
        if self.source_index is not None:
            parts.append(f"fuente #{self.source_index + 1}")
        if self.field_name is not None:
            parts.append(f"campo '{self.field_name}'")
        prefix = " | ".join(parts)
        return f"{prefix}: {self.message}" if prefix else self.message


class PipelineError(Exception):
    """Error base del pipeline."""


class SourcesValidationError(PipelineError):
    """Fallo de validación de sources.yml o de un payload JSON."""

    def __init__(self, issues: list[ValidationIssue] | list[str]) -> None:
        self.issues = issues
        lines = [
            item.format_line() if isinstance(item, ValidationIssue) else str(item)
            for item in issues
        ]
        super().__init__("\n".join(f"  - {line}" for line in lines))


class MissingDependencyError(PipelineError):
    """Falta un binario del sistema o la GPU necesaria."""

    def __init__(self, missing: list[str]) -> None:
        self.missing = missing
        super().__init__("Faltan dependencias del sistema: " + ", ".join(missing))


class PreconditionError(PipelineError):
    """Precondición no cumplida (por ejemplo fuente sin preparación completa)."""


class MediaError(PipelineError):
    """Error al descargar, sondear o procesar un vídeo concreto."""
