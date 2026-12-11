# Guía de validación rápida: Pipeline de análisis de teasers

**Branch**: `001-frame-analysis-pipeline` | **Fecha**: 2026-12-11 | **Contratos**: [sources-schema.md](contracts/sources-schema.md), [cli-contract.md](contracts/cli-contract.md), [review-skill-contract.md](contracts/review-skill-contract.md)

Esta guía define los escenarios ejecutables para comprobar el pipeline de extremo a extremo tras la implementación.

## Prerrequisitos en la máquina local

Comprobar que las herramientas del sistema y la GPU están disponibles:

```sh
which uv ffmpeg ffprobe yt-dlp gio typst
nvidia-smi --query-gpu=name,memory.total --format=csv,noheader
fc-list :lang=ja family | head -n 5
```

Resultado esperado: los seis binarios resuelven en `PATH`, `nvidia-smi` muestra la GPU NVIDIA y `fc-list` lista `Noto Sans CJK JP`.

## Escenario 1: Lint y suite de pruebas sin GPU (CI y local)

```sh
uv run ruff check .
uv run pytest
```

Resultado esperado:
- `ruff` termina con código `0` sin avisos.
- `pytest` pasa toda la suite (validación de `sources.yml`, máquina de estados, lógica de deduplicado/limpieza, ZNCC de duplicados por evento, mosaicos/notas, generación Typst, salida no-TTY y paridad de la skill en `.agents/skills/` y `.claude/skills/`).

## Escenario 2: Validación previa de `sources.yml` (FR-001 a FR-004)

```sh
uv run p6-pipeline validate --sources sources.yml --json
```

Resultado esperado:
- Código `0`.
- `start: 2:10` aparece normalizado como `start_seconds: 130.0`, con `source_key` distinto de un vídeo entero.
- Si se introduce un error de prueba (ej. `start: 2:75` o un campo mal escrito en un archivo temporal), `validate` devuelve código `2` citando línea, evento, fuente y campo antes de descargar ningún byte.

## Escenario 3: Preparación completa desde un solo comando (US1, SC-001, SC-003)

```sh
./RUNME.sh
```

Resultado esperado:
- Arranca sin hacer preguntas interactivas y corre con `nice 19` e `ionice -c3`.
- En terminal interactiva muestra colores por estado, spinner, evento, vídeo, paso actual y progreso (`hecho/total`).
- En salida redirigida (`./RUNME.sh | tee /tmp/p6-run.log`) el log contiene texto plano sin secuencias ANSI ni códigos de retorno de carro.
- Crea las carpetas bajo `video/sources/` y `frames/events/<event_slug>/<source_key>/` sin tocar `video/game-awards.mkv` ni `frames/game-awards/`.
- Si dos URLs del mismo evento son el mismo vídeo, una queda en `ready` (mayor bitrate o resolución) y la otra en `duplicate` con referencia a la ganadora (FR-003a).
- Ningún fotograma descartado se borra de forma definitiva: aparecen en `gio trash --list` (SC-007).
- Al acabar, imprime el resumen final e indica qué fuentes están listas para pedir la revisión al agente, sin gastar tokens (FR-025).

## Escenario 4: Reanudación e idempotencia (US2, SC-002)

1. Relanzar `./RUNME.sh` sin editar `sources.yml`:
   - Resultado esperado: todos los pasos salen como `SALTADA`, no descarga ningún byte y termina en menos de 30 segundos.
2. Interrumpir una fuente nueva a mitad de extracción (`Ctrl+C`) y relanzar `./RUNME.sh`:
   - Resultado esperado: la fuente interrumpida queda en `in_progress`, los fotogramas parciales pasan a `gio trash` y la siguiente ejecución completa el paso sin dar por buena una carpeta a medias.
3. Cambiar `start` de una fuente en un `sources.yml` de prueba y relanzar:
   - Resultado esperado: genera un `source_key` distinto sin mezclar los fotogramas del tramo anterior.

## Escenario 5: Revisión en dos pasadas con la skill (US3, SC-004, SC-006)

1. Comprobar el estado desde CLI:
   ```sh
   uv run p6-pipeline review-status --json
   ```
   Confirmar que solo las fuentes con preparación completa figuran en `ready_sources` y las duplicadas en `duplicate_sources`.
2. Probar la guarda de fuente incompleta (FR-020): pedir al agente que revise una fuente de `incomplete_sources` y comprobar que rechaza la revisión indicando qué pasos faltan y que ejecute `./RUNME.sh`.
3. Pedir al agente (Claude Code o Antigravity) que ejecute la skill `p6-frame-review` sobre las fuentes listas:
   - El agente coordinador solo maneja salidas JSON y delega los mosaicos (Pasada 1) y los PNG candidatos (Pasada 2) a subagentes.
   - Al acabar, `uv run p6-pipeline review-status --json` muestra `coverage_pct: 100.0` y `pending_count: 0` en todas las fuentes revisadas.
   - `analysis/notes/<event_slug>__<source_key>.json` contiene notas para el 100 % de los fotogramas preparados (candidatos con puntuación 1-5 y no candidatos marcados como vistos).
   - `relevant/<event_slug>/<source_key>/` contiene copias PNG de todos los fotogramas con `relevance >= 4`, sin mover ni alterar `frames/events/.../prepared/`.
4. Volver a invocar la skill sin añadir fuentes nuevas:
   - Resultado esperado: detecta `pending_count == 0` y no relanza subagentes de visión.

## Escenario 6: Generación de la presentación PDF (US4, SC-005)

```sh
uv run p6-pipeline build-pdf --min-relevance 4 --json
```

Resultado esperado:
- Genera `analysis/persona-6-analysis.pdf` con código `0`.
- El PDF abre en un visor con formato 16:9, ordenado por fecha de evento, vídeo y marca de tiempo ascendente.
- Cada fotograma relevante tiene su propia diapositiva con imagen, descripción, evento, vídeo y marca de tiempo.
- Los fotogramas con texto en japonés muestran el texto original en caracteres CJK legibles y su traducción al español; los fotogramas sin texto omiten los bloques de texto original y traducción.
- `git status` muestra solo los cambios esperados (nunca archivos bajo `video/`, `frames/`, `relevant/` ni `analysis/.build/`).
