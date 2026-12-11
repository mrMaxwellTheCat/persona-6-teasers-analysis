# Contrato de CLI: `RUNME.sh` y `p6-pipeline`

**Feature**: `001-frame-analysis-pipeline` | **Requisitos**: FR-005 a FR-018, FR-023 a FR-028

## 1. Punto de entrada de usuario: `./RUNME.sh`

`RUNME.sh` es el único comando que ejecuta Lauren para preparar los fotogramas de todas las fuentes. No hace preguntas interactivas y no consume tokens de IA (FR-005, FR-025).

```sh
./RUNME.sh [opciones]
```

Internamente ejecuta:

```sh
exec nice -n 19 ionice -c3 uv run --python 3.13 --with numpy --with 'cupy-cuda13x[ctk]' p6-pipeline run "$@"
```

### Comportamiento por defecto

1. Verifica dependencias del sistema (`uv`, `ffmpeg`, `ffprobe`, `yt-dlp`, `gio`, GPU CUDA/OpenCL). Si falta alguna, muestra cuál falta y sale con código `3`.
2. Valida `sources.yml` completo antes de bajar nada. Si hay errores, los lista con línea y sale con código `2`.
3. Por cada evento en `sources.yml`:
   - Ejecuta `download` de cada fuente del evento (saltando las ya descargadas).
   - Ejecuta `fingerprint` y `event_dedup` cuando el evento tiene 2 o más fuentes descargadas, marcando las copias de menor detalle como `duplicate` (FR-003a).
   - Para cada fuente activa del evento, ejecuta en orden `extract` -> `dedup` -> `clean` -> `enhance` -> `mosaics`, saltando cada paso ya completado (FR-011).
4. Un error en una fuente marca esa fuente en `error`, registra el motivo y continúa con las demás (FR-009).
5. Muestra el resumen final por fuente (`LISTA`, `SALTADA`, `DUPLICADA`, `ERROR`) e indica qué fuentes están listas para que Lauren pida la revisión a su agente (FR-008, FR-025).

### Opciones de `p6-pipeline run`

| Flag | Defecto | Descripción |
|---|---|---|
| `--sources PATH` | `sources.yml` | Ruta al archivo de fuentes. |
| `--qp INT` | `40` | Calidad `constqp` de `av1_nvenc` (0-255). |
| `--fine FLOAT` | `5.0` | Distancia máxima de bloque fino (`16 px`) en deduplicado. |
| `--min-free-gb FLOAT` | `2.0` | Espacio mínimo libre en disco requerido antes de procesar una fuente. |
| `--no-color` | auto | Fuerza salida de texto plano sin colores ni animaciones. |

### Reglas de salida TTY frente a no-TTY (FR-006, FR-007)

- **TTY interactiva (`stdout.isatty()` y sin `--no-color` ni `NO_COLOR`)**:
  - Encabezado de evento, spinner animado, barra de progreso global (fuentes) y barra del paso actual (`hecho/total`, velocidad/ETA).
  - Paleta por estado: en curso (`cyan`/`blue`), completado (`green`), saltado (`bright_black`/`cyan`), duplicado (`yellow`), error (`red`).
  - Tabla resumen final en color.
- **Salida redirigida o `--no-color`**:
  - Cero códigos ANSI, cero secuencias `\r` de redibujado y cero spinners.
  - Líneas planas con formato `[EVENTO] [FUENTE] [PASO] estado: detalle` y tabla resumen en texto plano.

---

## 2. Subcomandos deterministas de `p6-pipeline`

Los siguientes subcomandos corren con `uv run p6-pipeline <subcomando>` sin necesidad de CuPy ni GPU (salvo `run`). Sirven para pruebas y para la skill `p6-frame-review`.

### `p6-pipeline validate [--sources sources.yml] [--json]`
- Valida `sources.yml` y devuelve `0` si es válido o `2` con la lista de errores.
- Con `--json`, imprime en `stdout` los eventos y fuentes normalizados (`event_slug`, `source_key`, `start_seconds`, `end_seconds`).

### `p6-pipeline review-status [--sources sources.yml] [--batch-mosaics 3] [--json]`
- Inspecciona todas las fuentes de `sources.yml`, sus `state.json` y sus archivos en `analysis/notes/`.
- Salida JSON:
  ```json
  {
    "ready_sources": [
      {
        "event_name": "The Game Awards 2026",
        "event_date": "2026/12/11",
        "event_slug": "2026-12-11-the-game-awards-2026",
        "source_key": "yt-DxDmDGZkick__from-0h02m10s-to-end",
        "video_title": "...",
        "prepared_count": 320,
        "reviewed_count": 0,
        "pending_count": 320,
        "coverage_pct": 0.0,
        "pending_mosaic_batches": [
          {
            "batch_id": 1,
            "mosaics": [
              {
                "mosaic_id": "mosaic-001",
                "path": "frames/events/.../mosaics/mosaic-001.webp",
                "pending_frame_ids": ["000001", "000004"]
              }
            ]
          }
        ]
      }
    ],
    "incomplete_sources": [
      {
        "event_slug": "...",
        "source_key": "...",
        "status": "in_progress",
        "missing_steps": ["clean", "enhance", "mosaics"],
        "action": "Ejecuta ./RUNME.sh para completar la preparación antes de revisar."
      }
    ],
    "duplicate_sources": [
      {
        "event_slug": "...",
        "source_key": "...",
        "duplicate_of": "...",
        "duplicate_reason": "..."
      }
    ],
    "error_sources": []
  }
  ```

### `p6-pipeline build-mosaics --event <event_slug> --source <source_key> [--cols 4] [--rows 4] [--force]`
- Genera (o regenera con `--force`) los mosaicos WebP en `frames/events/<event_slug>/<source_key>/mosaics/` y su `mosaics_index.json`.
- Falla con código `4` si el paso `enhance` no está completo.

### `p6-pipeline record-triage --event <event_slug> --source <source_key> --input <triage.json> [--candidate-batch-size 6] [--json]`
- Valida la salida de primera pasada (`candidates` y `non_candidates`).
- Guarda cada `non_candidate` en `analysis/notes/<event_slug>__<source_key>.json` con `status: "reviewed_non_candidate"` (FR-021b).
- Decodifica cada `candidate` de `prepared/<frame_id>.avif` a `candidates/<frame_id>.png` sin alterar `prepared/`.
- Devuelve en JSON los lotes listos para la segunda pasada (rutas PNG + `frame_id` + `timestamp_hms` + `timestamp_seconds`).

### `p6-pipeline record-notes --event <event_slug> --source <source_key> --input <notes.json> [--json]`
- Valida cada nota de segunda pasada contra el contrato de FR-022.
- Fusiona las notas en `analysis/notes/<event_slug>__<source_key>.json` de forma atómica.
- Devuelve resumen de cobertura (`reviewed_count`, `pending_count`, `coverage_pct`, `relevant_at_4_plus`).

### `p6-pipeline collect-relevant [--sources sources.yml] [--min-relevance 4] [--json]`
- Recorre `analysis/notes/*.json` de fuentes activas (excluyendo fuentes marcadas `duplicate`).
- Copia (decodificando desde `prepared/<frame_id>.avif` a PNG sin pérdida) todo fotograma con `relevance >= min_relevance` en `relevant/<event_slug>/<source_key>/<frame_id>_<hh>h<mm>m<ss>s.png`, saltando los que ya existan. No mueve ni toca los originales en `prepared/` (FR-023).

### `p6-pipeline build-pdf [--sources sources.yml] [--min-relevance 4] [--output analysis/persona-6-analysis.pdf] [--json]`
- Carga las notas relevantes de todas las fuentes activas, ordenadas por `(event_date, event_order, source_order, timestamp_seconds)` (FR-027).
- Asegura imágenes PNG listas para incrustar (reutilizando `relevant/` o decodificando en `analysis/.build/images/`).
- Genera `analysis/.build/presentation.typ` omitiendo bloques vacíos de texto original o traducción (FR-028).
- Compila con `typst compile` a `--output` y devuelve en JSON la ruta del PDF, el número de diapositivas y el desglose por evento.

---

## 3. Códigos de salida

| Código | Significado |
|---|---|
| `0` | Éxito (en `run`, todas las fuentes activas terminaron listas o saltadas, y las duplicadas se marcaron sin error). |
| `1` | Error parcial en `run` (una o más fuentes fallaron mientras las demás completaron) o error inesperado de ejecución. |
| `2` | Error de validación de `sources.yml` o de un payload JSON de entrada. |
| `3` | Falta una dependencia obligatoria del sistema (`ffmpeg`, `ffprobe`, `yt-dlp`, `gio`, `typst` o GPU CUDA/OpenCL). |
| `4` | Precondición no cumplida (ej. intentar revisar o construir mosaicos de una fuente sin preparación completa, FR-020). |
