# persona-6-teasers-analysis

Análisis fotograma a fotograma de los teasers de Persona 6.

## Estructura

- `sources.yml`: eventos y URLs (con tramos opcionales `start`/`end`) que procesa el pipeline.
- `RUNME.sh`: único punto de entrada para preparar todos los fotogramas en GPU con prioridad mínima (`nice 19`, `ionice -c3`). Inyecta `numpy` y `cupy-cuda13x[ctk]` con Python 3.13 en tiempo de ejecución para mantener `pyproject.toml` ligero y compatible con CI sin GPU.
- `src/p6_pipeline/`: paquete CLI `p6-pipeline` (validación YAML 1.2, descarga, deduplicado de vídeos por evento, extracción/deduplicado/limpieza/mejora GPU, mosaicos WebP, registro de notas, relevantes y PDF con Typst).
- `frames-wizard.py`: asistente interactivo legado (PEP 723, `numpy` y CuPy inline).
- `.agents/skills/p6-frame-review/` y `.claude/skills/p6-frame-review/`: skill sincronizada para revisión en dos pasadas con subagentes.
- `video/`, `frames/`, `relevant/`, `analysis/.build/`: medios pesados y temporales, fuera de git.
- `analysis/notes/` y `analysis/persona-6-analysis.pdf`: notas de revisión y presentación PDF, en git.
- `.specify/`, `.claude/skills/speckit-*`, `.agents/skills/speckit-*`: Spec Kit.

## Comandos

- Preparar fuentes: `./RUNME.sh`
- Validar `sources.yml`: `uv run p6-pipeline validate --sources sources.yml --json`
- Estado de revisión: `uv run p6-pipeline review-status --json`
- Lint: `uv run ruff check .`
- Tests: `uv run pytest`

## Convenciones

- El trabajo pesado va en la GPU (NVDEC, NVENC, OpenCL, CuPy) y con prioridad mínima (`nice 19`, `ionice -c3`).
- Nada se borra: lo descartado va a la papelera con `gio trash`.
- `numpy` y `cupy-cuda13x[ctk]` no entran en `pyproject.toml`.
