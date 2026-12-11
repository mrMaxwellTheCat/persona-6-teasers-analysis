"""Interfaz de terminal Rich (TTY) y texto plano sin ANSI (no-TTY)."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from typing import ClassVar, TextIO

from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskID,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.table import Table


@dataclass(frozen=True)
class SummaryRow:
    """Fila de resultado final por fuente."""

    event_name: str
    source_label: str
    status: str  # LISTA | SALTADA | DUPLICADA | ERROR
    frames_info: str
    detail: str


class BaseReporter:
    """Interfaz común de reporte para modo interactivo y plano."""

    def start_run(self, total_events: int, total_sources: int) -> None:
        raise NotImplementedError

    def start_event(self, event_name: str, event_date: str, source_count: int) -> None:
        raise NotImplementedError

    def step_skipped(self, event_name: str, source_label: str, step: str, detail: str = "") -> None:
        raise NotImplementedError

    def start_step(
        self, event_name: str, source_label: str, step: str, total: float | None = None
    ) -> None:
        raise NotImplementedError

    def update_step(self, completed: float, total: float | None = None) -> None:
        raise NotImplementedError

    def finish_step(self, detail: str = "") -> None:
        raise NotImplementedError

    def source_event(
        self, event_name: str, source_label: str, status: str, detail: str = ""
    ) -> None:
        raise NotImplementedError

    def finish_run(self, rows: list[SummaryRow], ready_count: int) -> None:
        raise NotImplementedError


class PlainReporter(BaseReporter):
    """Salida en texto plano sin códigos ANSI ni redibujado de barras."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream or sys.stdout
        self._current_ctx: tuple[str, str, str] | None = None

    def _emit(self, line: str) -> None:
        self._stream.write(line + "\n")
        self._stream.flush()

    def start_run(self, total_events: int, total_sources: int) -> None:
        self._emit(
            f"[PIPELINE] Inicio: {total_events} eventos, {total_sources} fuentes"
        )

    def start_event(self, event_name: str, event_date: str, source_count: int) -> None:
        self._emit(f"[EVENTO] {event_name} ({event_date}) - {source_count} fuentes")

    def step_skipped(self, event_name: str, source_label: str, step: str, detail: str = "") -> None:
        suffix = f" ({detail})" if detail else ""
        self._emit(f"[{event_name}] [{source_label}] [{step}] SALTADO{suffix}")

    def start_step(
        self, event_name: str, source_label: str, step: str, total: float | None = None
    ) -> None:
        self._current_ctx = (event_name, source_label, step)
        total_txt = f" (total: {int(total)})" if total else ""
        self._emit(f"[{event_name}] [{source_label}] [{step}] EN CURSO{total_txt}")

    def update_step(self, completed: float, total: float | None = None) -> None:
        # En modo no-TTY no saturamos el log con cada fotograma.
        return

    def finish_step(self, detail: str = "") -> None:
        if self._current_ctx is None:
            return
        event_name, source_label, step = self._current_ctx
        suffix = f": {detail}" if detail else ""
        self._emit(f"[{event_name}] [{source_label}] [{step}] HECHO{suffix}")
        self._current_ctx = None

    def source_event(
        self, event_name: str, source_label: str, status: str, detail: str = ""
    ) -> None:
        suffix = f": {detail}" if detail else ""
        self._emit(f"[{event_name}] [{source_label}] {status}{suffix}")

    def finish_run(self, rows: list[SummaryRow], ready_count: int) -> None:
        self._emit("")
        self._emit("=== Resumen ===")
        for row in rows:
            self._emit(
                f"  {row.status:9s} | {row.event_name} | {row.source_label}"
                f" | {row.frames_info} | {row.detail}"
            )
        self._emit("")
        if ready_count > 0:
            self._emit(
                f"Fuentes listas para revisión: {ready_count}. "
                "Pide a tu agente que ejecute la skill p6-frame-review."
            )
        else:
            self._emit("No hay fuentes listas para revisión.")


class RichReporter(BaseReporter):
    """Salida interactiva con colores, animaciones y barras de progreso Rich."""

    STATUS_STYLES: ClassVar[dict[str, str]] = {
        "LISTA": "bold green",
        "SALTADA": "cyan",
        "DUPLICADA": "yellow",
        "ERROR": "bold red",
    }

    def __init__(self, console: Console | None = None) -> None:
        self.console = console or Console()
        self._progress: Progress | None = None
        self._step_task: TaskID | None = None
        self._current_ctx: tuple[str, str, str] | None = None

    def start_run(self, total_events: int, total_sources: int) -> None:
        self.console.print(
            Panel.fit(
                f"[bold green]Persona 6 Teaser Pipeline[/bold green]\n"
                f"[dim]{total_events} eventos · {total_sources} fuentes · GPU + prioridad mínima[/dim]",
                border_style="green",
            )
        )

    def start_event(self, event_name: str, event_date: str, source_count: int) -> None:
        self.console.print(
            f"\n[bold cyan]▸ {event_name}[/bold cyan] [dim]({event_date} · {source_count} fuentes)[/dim]"
        )

    def step_skipped(self, event_name: str, source_label: str, step: str, detail: str = "") -> None:
        suffix = f" [dim]({detail})[/dim]" if detail else ""
        self.console.print(f"  [cyan]↷[/cyan] [bold]{source_label}[/bold] · {step} [cyan]saltado[/cyan]{suffix}")

    def start_step(
        self, event_name: str, source_label: str, step: str, total: float | None = None
    ) -> None:
        self._stop_progress()
        self._current_ctx = (event_name, source_label, step)
        self._progress = Progress(
            SpinnerColumn(style="cyan"),
            TextColumn("[bold blue]{task.description}[/bold blue]"),
            BarColumn(bar_width=32),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=self.console,
            transient=True,
        )
        self._progress.start()
        self._step_task = self._progress.add_task(
            f"{source_label} · {step}",
            total=total,
        )

    def update_step(self, completed: float, total: float | None = None) -> None:
        if self._progress is None or self._step_task is None:
            return
        kwargs: dict[str, float] = {"completed": completed}
        if total is not None:
            kwargs["total"] = total
        self._progress.update(self._step_task, **kwargs)

    def _stop_progress(self) -> None:
        if self._progress is not None:
            self._progress.stop()
            self._progress = None
            self._step_task = None

    def finish_step(self, detail: str = "") -> None:
        self._stop_progress()
        if self._current_ctx is None:
            return
        _, source_label, step = self._current_ctx
        suffix = f" [dim]({detail})[/dim]" if detail else ""
        self.console.print(f"  [green]✓[/green] [bold]{source_label}[/bold] · {step}{suffix}")
        self._current_ctx = None

    def source_event(
        self, event_name: str, source_label: str, status: str, detail: str = ""
    ) -> None:
        self._stop_progress()
        style = self.STATUS_STYLES.get(status, "white")
        suffix = f": {detail}" if detail else ""
        self.console.print(f"  [{style}]{status}[/{style}] [bold]{source_label}[/bold]{suffix}")

    def finish_run(self, rows: list[SummaryRow], ready_count: int) -> None:
        self._stop_progress()
        table = Table(title="Resumen del pipeline", show_lines=False)
        table.add_column("Evento", style="bold")
        table.add_column("Fuente")
        table.add_column("Estado")
        table.add_column("Fotogramas", justify="right")
        table.add_column("Detalle")

        for row in rows:
            style = self.STATUS_STYLES.get(row.status, "white")
            table.add_row(
                row.event_name,
                row.source_label,
                f"[{style}]{row.status}[/{style}]",
                row.frames_info,
                row.detail,
            )

        self.console.print()
        self.console.print(table)
        if ready_count > 0:
            self.console.print(
                Panel.fit(
                    f"[bold green]Fuentes listas para revisión: {ready_count}[/bold green]\n"
                    "RUNME.sh no gasta tokens. Pide a tu agente que ejecute la skill "
                    "[bold cyan]p6-frame-review[/bold cyan].",
                    border_style="green",
                )
            )
        else:
            self.console.print("[yellow]No hay fuentes listas para revisión.[/yellow]")


def create_reporter(no_color: bool = False, stream: TextIO | None = None) -> BaseReporter:
    """Devuelve RichReporter si stdout es TTY interactiva y hay color; PlainReporter si no."""
    target = stream or sys.stdout
    is_tty = bool(getattr(target, "isatty", lambda: False)())
    if no_color or not is_tty or os.environ.get("NO_COLOR"):
        return PlainReporter(stream=target)
    return RichReporter(console=Console(file=target))
