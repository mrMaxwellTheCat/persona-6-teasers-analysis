"""Carga YAML 1.2 y validación estricta de sources.yml."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from ruamel.yaml import YAML
from ruamel.yaml.error import MarkedYAMLError, YAMLError

from p6_pipeline.models import (
    EventSpec,
    SourceSpec,
    SourcesValidationError,
    ValidationIssue,
)

EVENT_ALLOWED_KEYS = frozenset({"event", "date", "sources"})
SOURCE_ALLOWED_KEYS = frozenset({"link", "start", "end"})
DATE_RE = re.compile(r"^\d{4}/\d{2}/\d{2}$")
YOUTUBE_HOSTS = frozenset(
    {
        "youtube.com",
        "www.youtube.com",
        "m.youtube.com",
        "music.youtube.com",
        "youtu.be",
    }
)


def slugify_ascii(text: str) -> str:
    """Convierte un nombre arbitrario en slug ASCII minúsculas en kebab-case."""
    normalized = unicodedata.normalize("NFKD", text)
    ascii_only = normalized.encode("ascii", "ignore").decode("ascii").lower()
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_only).strip("-")
    return slug or "event"


def parse_timestamp(value: Any) -> float:
    """Interpreta s, m:ss o h:mm:ss (o número de segundos) y devuelve segundos >= 0."""
    if isinstance(value, bool):
        raise TypeError("valor booleano no válido")
    if isinstance(value, (int, float)):
        secs = float(value)
        if not math.isfinite(secs) or secs < 0:
            raise ValueError(f"marca de tiempo negativa o inválida '{value}'")
        return secs
    if not isinstance(value, str):
        raise TypeError(f"tipo no válido '{type(value).__name__}'")

    raw = value.strip()
    if not raw:
        raise ValueError("marca de tiempo vacía")

    parts = raw.split(":")
    if len(parts) == 1:
        if not re.fullmatch(r"\d+(\.\d+)?", parts[0]):
            raise ValueError(f"marca de tiempo no válida '{value}' (usa s, m:ss o h:mm:ss)")
        return float(parts[0])
    if len(parts) == 2:
        if not re.fullmatch(r"\d+", parts[0]) or not re.fullmatch(r"\d{1,2}(\.\d+)?", parts[1]):
            raise ValueError(f"marca de tiempo no válida '{value}' (usa s, m:ss o h:mm:ss)")
        minutes = int(parts[0])
        secs = float(parts[1])
        if secs >= 60:
            raise ValueError(f"marca de tiempo no válida '{value}' (segundos deben ser < 60)")
        return minutes * 60.0 + secs
    if len(parts) == 3:
        if (
            not re.fullmatch(r"\d+", parts[0])
            or not re.fullmatch(r"\d{1,2}", parts[1])
            or not re.fullmatch(r"\d{1,2}(\.\d+)?", parts[2])
        ):
            raise ValueError(f"marca de tiempo no válida '{value}' (usa s, m:ss o h:mm:ss)")
        hours = int(parts[0])
        minutes = int(parts[1])
        secs = float(parts[2])
        if minutes >= 60 or secs >= 60:
            raise ValueError(
                f"marca de tiempo no válida '{value}' (minutos y segundos deben ser < 60)"
            )
        return hours * 3600.0 + minutes * 60.0 + secs

    raise ValueError(f"marca de tiempo no válida '{value}' (usa s, m:ss o h:mm:ss)")


def _format_seconds_tag(seconds: float) -> str:
    whole = int(seconds)
    millis = round((seconds - whole) * 1000)
    if millis == 1000:
        whole += 1
        millis = 0
    h = whole // 3600
    m = (whole % 3600) // 60
    s = whole % 60
    if millis:
        return f"{h}h{m:02d}m{s:02d}.{millis:03d}s"
    return f"{h}h{m:02d}m{s:02d}s"


def format_trim_tag(start_seconds: float | None, end_seconds: float | None) -> str:
    """Genera el sufijo determinista de tramo para source_key."""
    if start_seconds is None and end_seconds is None:
        return "full"
    start_part = _format_seconds_tag(start_seconds or 0.0)
    end_part = "end" if end_seconds is None else _format_seconds_tag(end_seconds)
    return f"from-{start_part}-to-{end_part}"


def extract_video_key(url: str) -> str:
    """Extrae una clave estable de vídeo para YouTube o un hash corto para otras URLs."""
    parsed = urlparse(url.strip())
    host = (parsed.hostname or "").lower()
    if host in YOUTUBE_HOSTS:
        if host == "youtu.be":
            vid = parsed.path.lstrip("/").split("/")[0]
            if vid:
                return f"yt-{vid}"
        elif parsed.path == "/watch":
            qs = parse_qs(parsed.query)
            vid = (qs.get("v") or [""])[0]
            if vid:
                return f"yt-{vid}"
        else:
            segments = [seg for seg in parsed.path.split("/") if seg]
            if len(segments) >= 2 and segments[0] in {"shorts", "live", "embed"}:
                return f"yt-{segments[1]}"
    digest = hashlib.sha256(url.strip().encode("utf-8")).hexdigest()[:12]
    return f"url-{digest}"


def _is_valid_http_url(value: Any) -> bool:
    if not isinstance(value, str):
        return False
    parsed = urlparse(value.strip())
    return parsed.scheme in {"http", "https"} and bool(parsed.netloc)


def _node_line(node: Any) -> int | None:
    lc = getattr(node, "lc", None)
    if lc is not None and getattr(lc, "line", None) is not None:
        return int(lc.line) + 1
    return None


def _key_line(mapping: Any, key: str) -> int | None:
    lc = getattr(mapping, "lc", None)
    if lc is not None:
        try:
            pos = lc.key(key)
        except (AttributeError, KeyError, IndexError, TypeError):
            pos = None
        if pos and pos[0] is not None:
            return int(pos[0]) + 1
    return _node_line(mapping)


def _item_line(seq: Any, idx: int) -> int | None:
    lc = getattr(seq, "lc", None)
    if lc is not None:
        try:
            pos = lc.item(idx)
        except (AttributeError, KeyError, IndexError, TypeError):
            pos = None
        if pos and pos[0] is not None:
            return int(pos[0]) + 1
    return _node_line(seq)


def load_sources(path: Path) -> list[EventSpec]:
    """Carga y valida sources.yml entero antes de ejecutar el pipeline."""
    if not path.is_file():
        raise SourcesValidationError(
            [ValidationIssue(None, None, None, None, f"no existe el archivo '{path}'")]
        )

    yaml = YAML(typ="rt")
    try:
        raw_text = path.read_text(encoding="utf-8")
        data = yaml.load(raw_text)
    except MarkedYAMLError as exc:
        line = exc.problem_mark.line + 1 if exc.problem_mark is not None else None
        problem = exc.problem or str(exc)
        raise SourcesValidationError(
            [ValidationIssue(line, None, None, None, f"YAML mal formado: {problem}")]
        ) from exc
    except YAMLError as exc:
        raise SourcesValidationError(
            [ValidationIssue(None, None, None, None, f"YAML mal formado: {exc}")]
        ) from exc

    if not isinstance(data, list) or len(data) == 0:
        raise SourcesValidationError(
            [
                ValidationIssue(
                    1, None, None, None, "el nivel raíz debe ser una lista no vacía de eventos"
                )
            ]
        )

    issues: list[ValidationIssue] = []
    events: list[EventSpec] = []
    seen_slugs: dict[str, int | None] = {}

    for ev_idx, ev_node in enumerate(data):
        ev_line = _node_line(ev_node) or _item_line(data, ev_idx)
        if not isinstance(ev_node, dict):
            issues.append(
                ValidationIssue(
                    ev_line, f"#{ev_idx + 1}", None, None, "cada evento debe ser un mapa YAML"
                )
            )
            continue

        raw_name = ev_node.get("event")
        ev_label = (
            raw_name.strip()
            if isinstance(raw_name, str) and raw_name.strip()
            else f"#{ev_idx + 1}"
        )

        for key in ev_node:
            if key not in EVENT_ALLOWED_KEYS:
                issues.append(
                    ValidationIssue(
                        _key_line(ev_node, str(key)),
                        ev_label,
                        None,
                        str(key),
                        "campo no reconocido (permitidos: event, date, sources)",
                    )
                )

        if not isinstance(raw_name, str) or not raw_name.strip():
            issues.append(
                ValidationIssue(
                    _key_line(ev_node, "event"),
                    ev_label,
                    None,
                    "event",
                    "falta el nombre del evento o está vacío",
                )
            )
            ev_name = ""
        else:
            ev_name = raw_name.strip()

        raw_date = ev_node.get("date")
        ev_date = ""
        if not isinstance(raw_date, str) or not DATE_RE.fullmatch(raw_date.strip()):
            issues.append(
                ValidationIssue(
                    _key_line(ev_node, "date"),
                    ev_label,
                    None,
                    "date",
                    f"fecha no válida '{raw_date}' (usa AAAA/MM/DD)",
                )
            )
        else:
            candidate_date = raw_date.strip()
            try:
                datetime.strptime(candidate_date, "%Y/%m/%d")
                ev_date = candidate_date
            except ValueError:
                issues.append(
                    ValidationIssue(
                        _key_line(ev_node, "date"),
                        ev_label,
                        None,
                        "date",
                        f"fecha inexistente en el calendario '{candidate_date}'",
                    )
                )

        event_slug = ""
        if ev_name and ev_date:
            event_slug = f"{ev_date.replace('/', '-')}-{slugify_ascii(ev_name)}"
            if event_slug in seen_slugs:
                prev_line = seen_slugs[event_slug]
                issues.append(
                    ValidationIssue(
                        ev_line,
                        ev_label,
                        None,
                        "event",
                        f"evento duplicado '{event_slug}' (ya definido en línea {prev_line})",
                    )
                )
            else:
                seen_slugs[event_slug] = ev_line

        raw_sources = ev_node.get("sources")
        if not isinstance(raw_sources, list) or len(raw_sources) == 0:
            issues.append(
                ValidationIssue(
                    _key_line(ev_node, "sources"),
                    ev_label,
                    None,
                    "sources",
                    "debe ser una lista con al menos una fuente",
                )
            )
            continue

        parsed_sources: list[SourceSpec] = []
        for src_idx, src_node in enumerate(raw_sources):
            src_line = _node_line(src_node) or _item_line(raw_sources, src_idx)
            if isinstance(src_node, str):
                url = src_node.strip()
                if not _is_valid_http_url(url):
                    issues.append(
                        ValidationIssue(
                            src_line,
                            ev_label,
                            src_idx,
                            "link",
                            f"URL no válida '{url}'",
                        )
                    )
                    continue
                video_key = extract_video_key(url)
                trim_tag = format_trim_tag(None, None)
                parsed_sources.append(
                    SourceSpec(
                        event_slug=event_slug,
                        event_name=ev_name,
                        event_date=ev_date,
                        event_order=ev_idx,
                        source_index=src_idx,
                        url=url,
                        start_raw=None,
                        end_raw=None,
                        start_seconds=None,
                        end_seconds=None,
                        video_key=video_key,
                        trim_tag=trim_tag,
                        source_key=f"{video_key}__{trim_tag}",
                        line=src_line or 0,
                    )
                )
                continue

            if not isinstance(src_node, dict):
                issues.append(
                    ValidationIssue(
                        src_line,
                        ev_label,
                        src_idx,
                        None,
                        "cada fuente debe ser una URL o un objeto con 'link'",
                    )
                )
                continue

            for key in src_node:
                if key not in SOURCE_ALLOWED_KEYS:
                    issues.append(
                        ValidationIssue(
                            _key_line(src_node, str(key)),
                            ev_label,
                            src_idx,
                            str(key),
                            "campo no reconocido (permitidos: link, start, end)",
                        )
                    )

            raw_link = src_node.get("link")
            if not _is_valid_http_url(raw_link):
                issues.append(
                    ValidationIssue(
                        _key_line(src_node, "link"),
                        ev_label,
                        src_idx,
                        "link",
                        f"falta 'link' o URL no válida '{raw_link}'",
                    )
                )
                continue
            url = str(raw_link).strip()

            start_raw: str | None = None
            start_seconds: float | None = None
            if "start" in src_node and src_node["start"] is not None:
                start_raw = str(src_node["start"]).strip()
                try:
                    start_seconds = parse_timestamp(src_node["start"])
                except (ValueError, TypeError) as exc:
                    issues.append(
                        ValidationIssue(
                            _key_line(src_node, "start"),
                            ev_label,
                            src_idx,
                            "start",
                            str(exc),
                        )
                    )

            end_raw: str | None = None
            end_seconds: float | None = None
            if "end" in src_node and src_node["end"] is not None:
                end_raw = str(src_node["end"]).strip()
                try:
                    end_seconds = parse_timestamp(src_node["end"])
                    if end_seconds <= 0:
                        raise ValueError("el final del tramo debe ser mayor que 0")
                except (ValueError, TypeError) as exc:
                    issues.append(
                        ValidationIssue(
                            _key_line(src_node, "end"),
                            ev_label,
                            src_idx,
                            "end",
                            str(exc),
                        )
                    )

            if (
                start_seconds is not None
                and end_seconds is not None
                and start_seconds >= end_seconds
            ):
                issues.append(
                    ValidationIssue(
                        _key_line(src_node, "end"),
                        ev_label,
                        src_idx,
                        "end",
                        f"el final ({end_raw}) debe ser mayor que el inicio ({start_raw})",
                    )
                )

            video_key = extract_video_key(url)
            trim_tag = format_trim_tag(start_seconds, end_seconds)
            parsed_sources.append(
                SourceSpec(
                    event_slug=event_slug,
                    event_name=ev_name,
                    event_date=ev_date,
                    event_order=ev_idx,
                    source_index=src_idx,
                    url=url,
                    start_raw=start_raw,
                    end_raw=end_raw,
                    start_seconds=start_seconds,
                    end_seconds=end_seconds,
                    video_key=video_key,
                    trim_tag=trim_tag,
                    source_key=f"{video_key}__{trim_tag}",
                    line=src_line or 0,
                )
            )

        events.append(
            EventSpec(
                name=ev_name,
                date=ev_date,
                event_slug=event_slug,
                order_index=ev_idx,
                line=ev_line or 0,
                sources=tuple(parsed_sources),
            )
        )

    if issues:
        raise SourcesValidationError(issues)

    return events
