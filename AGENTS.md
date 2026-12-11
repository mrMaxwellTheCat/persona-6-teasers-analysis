# persona-6-teasers-analysis

Análisis fotograma a fotograma de los teasers de Persona 6 (The Game Awards 2026).

## Estructura

- `frames-wizard.py`: asistente que baja un vídeo (entero o un tramo), saca cada fotograma como AVIF y quita los repetidos. Es un script uv con dependencias inline (PEP 723): numpy y CuPy van ahí, no en `pyproject.toml`.
- `video/` y `frames/`: medios pesados, fuera de git.
- `.specify/`, `.claude/skills/speckit-*`, `.agents/skills/speckit-*`: Spec Kit (integraciones `claude` por defecto y `agy`, extensión git).

## Comandos

- Ejecutar el asistente: `./frames-wizard.py`
- Lint: `uv run ruff check .`
- Tests: `uv run pytest`

## Convenciones

- El trabajo pesado va en la GPU (NVDEC, NVENC, CuPy) y con prioridad mínima (`nice 19`, `ionice -c3`).
- Nada se borra: lo descartado va a la papelera con `gio trash`.
- Los autotests de la lógica pura son `assert` dentro del script; corren cada vez que se lanza.
