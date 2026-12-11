# Implementation Plan: Pipeline de análisis de teasers

**Branch**: `001-frame-analysis-pipeline` | **Date**: 2026-12-11 | **Spec**: [spec.md](spec.md)

**Input**: Feature specification from `/specs/001-frame-analysis-pipeline/spec.md`

## Summary

Construir un pipeline desatendido lanzado desde `./RUNME.sh` que valida `sources.yml`, descarga vídeos o tramos de YouTube reutilizando descargas previas, detecta vídeos duplicados dentro de cada evento en GPU para conservar la fuente de mayor detalle, extrae fotogramas en GPU (NVDEC + OpenCL HDR10 + NVENC AVIF), elimina repetidos y fotogramas vacíos o de fundido con CuPy enviando todo descarte a `gio trash`, mejora los fotogramas restantes con reducción de ruido y nitidez ligera en OpenCL sin IA y genera mosaicos WebP para revisión. Sobre esas salidas preparadas, publicar una skill de agente (`p6-frame-review`) sincronizada en `.agents/skills/` y `.claude/skills/` que orquesta subagentes en dos pasadas (triaje por mosaicos y lectura a resolución completa en PNG), guarda el 100 % de las notas en `analysis/notes/*.json`, copia los relevantes (`>= 4/5`) a `relevant/` y compila la presentación PDF 16:9 (`analysis/persona-6-analysis.pdf`) con Typst.

## Technical Context

**Language/Version**: Python 3.13+ (`>=3.13` en `pyproject.toml`, `.python-version` en `3.15` para CI y herramientas ligeras; ejecución GPU desde `RUNME.sh` con `uv run --python 3.13` porque `cupy-cuda13x` 14.2.0 publica wheels hasta `cp314`) + POSIX Bash en `RUNME.sh` + Typst 0.15.1 para PDF.

**Primary Dependencies**:
- Base en `pyproject.toml` (portables, sin CUDA, aptas para CI): `ruamel.yaml` (YAML 1.2 con números de línea), `rich` (barras, spinners, colores y degradación limpia), `pillow` (mosaicos WebP, lectura AVIF y exportación PNG).
- Inyectadas solo en ejecución GPU por `RUNME.sh` (fuera de `pyproject.toml`, siguiendo `AGENTS.md`): `numpy`, `cupy-cuda13x[ctk]`.
- Binarios del sistema ya presentes en la máquina objetivo: `uv` 0.13.13, `ffmpeg` 9.0.3 (con NVDEC, NVENC `av1_nvenc`, `scale_cuda`, `tonemap_opencl`, `nlmeans_opencl`, `unsharp_opencl`), `ffprobe`, `yt-dlp` 2026.12.06, `gio`, `typst` 0.15.1, fuentes `Adwaita Sans` y `Noto Sans CJK JP`.

**Storage**: Archivos locales en disco con frontera clara de git:
- Fuera de git (`.gitignore`): `video/sources/`, `frames/events/`, `relevant/`, `analysis/.build/`, más las carpetas previas sin tocar (`video/game-awards.mkv`, `frames/game-awards/`).
- En git: `sources.yml`, código y skills, `analysis/notes/<event_slug>__<source_key>.json` y `analysis/persona-6-analysis.pdf`.

**Testing**: `uv run pytest` y `uv run ruff check .` (sin requerir GPU en GitHub Actions `ubuntu-latest`). Pruebas unitarias e integración con fixtures sintéticos, comandos externos simulados y comprobación real de compilación Typst cuando el binario existe.

**Target Platform**: Linux x86_64 de escritorio con GPU NVIDIA RTX 5070 (12 GiB VRAM, CUDA 13) y papelera Freedesktop (`gio trash`); CI en `ubuntu-latest` sin GPU.

**Project Type**: CLI local de procesamiento de vídeo/imágenes + skill de agente dual (`.agents/skills/` y `.claude/skills/`) + generador de presentaciones PDF.

**Performance Goals**:
- Relanzar `./RUNME.sh` sin cambios en `sources.yml` en menos de 30 segundos sin descargar ni extraer bytes (SC-002).
- Todo el trabajo pesado de vídeo y píxeles en GPU (`NVDEC`, `scale_cuda`, `tonemap_opencl`, `nlmeans_opencl`, `unsharp_opencl`, `av1_nvenc`, `CuPy`) con prioridad mínima (`nice -n 19`, `ionice -c3`) para no congelar el escritorio.
- Envío a `gio trash` por lotes (hasta 500 rutas por llamada) y mejora en un único proceso `ffmpeg` por fuente.
- Revisión por agente en dos pasadas con cero imágenes en el contexto del coordinador (SC-006).

**Constraints**:
- Prohibido borrar vídeos o fotogramas de forma definitiva: todo descarte pasa por `gio trash` (FR-017, SC-007).
- Mejora sin IA ni reescalado generativo (FR-016).
- `RUNME.sh` no hace preguntas interactivas ni gasta tokens de IA (FR-005, FR-025).
- Compatibilidad de formato: los fotogramas archivados van en AVIF (NVENC), pero mosaicos van en WebP y candidatos/relevantes/PDF en PNG porque ni los modelos de visión ni Typst 0.15 admiten AVIF.
- Respetar intactos `frames-wizard.py`, `video/game-awards.mkv` y `frames/game-awards/`.

**Scale/Scope**: Decenas de fuentes de teaser (1 a 10 minutos cada una, hasta 4K 60 fps, ~300 a 1500 fotogramas preparados por fuente), decenas a pocos cientos de diapositivas relevantes en el PDF final.

## Constitution Check

*GATE: Must pass before Phase 0 research. Re-check after Phase 1 design.*

`.specify/memory/constitution.md` contiene todavía la plantilla inicial sin principios ratificados. En ausencia de cláusulas en ese archivo, los gates evalúan el cumplimiento frente a las convenciones del repositorio en `AGENTS.md`, el pipeline de CI en `.github/workflows/ci.yml` y las restricciones obligatorias de `spec.md`:

| Gate | Estado pre-diseño | Estado post-diseño | Verificación |
|---|---|---|---|
| Trabajo pesado en GPU y prioridad mínima (`nice 19`, `ionice -c3`) | Pasa | Pasa | `RUNME.sh` aplica `nice -n 19 ionice -c3` y `p6-pipeline run` lo refuerza al iniciar; decodificación, huella 1 fps, tonemap HDR10, deduplicado, limpieza, mejora OpenCL y codificación AVIF corren en GPU. |
| Nada se borra de forma definitiva (`gio trash`) | Pasa | Pasa | Todo fotograma descartado o salida parcial incompleta pasa por `trash.py` (`gio trash` por lotes); `relevant/` copia sin mover ni alterar `prepared/`. |
| CI verde sin GPU (`uv run ruff check .` y `uv run pytest`) | Pasa | Pasa | `numpy` y `cupy-cuda13x[ctk]` quedan fuera de `pyproject.toml`; la lógica pura se prueba en `pytest` sin CUDA. |
| Sin secretos ni llamadas de red pagadas en `RUNME.sh` | Pasa | Pasa | `RUNME.sh` no usa APIs de IA ni credenciales; la revisión solo corre cuando Lauren invoca la skill en su agente. |
| Frontera de git limpia (medios pesados fuera, notas y PDF dentro) | Pasa | Pasa | `.gitignore` excluye `video/`, `frames/`, `relevant/` y `analysis/.build/`; `analysis/notes/*.json` y `analysis/persona-6-analysis.pdf` entran en git. |
| Carpetas y script existentes sin alterar | Pasa | Pasa | `frames-wizard.py`, `video/game-awards.mkv` y `frames/game-awards/` permanecen intactos; las nuevas salidas usan `video/sources/` y `frames/events/`. |

No hay violaciones pendientes ni excepciones que justificar.

## Project Structure

### Documentation (this feature)

```text
specs/001-frame-analysis-pipeline/
├── plan.md                         # Este archivo (/speckit-plan)
├── research.md                     # Decisiones técnicas y pruebas de entorno (Fase 0)
├── data-model.md                   # Entidades, directorios, estados y reanudación (Fase 1)
├── quickstart.md                   # Escenarios ejecutables de validación (Fase 1)
├── contracts/
│   ├── sources-schema.md           # Contrato y errores de sources.yml
│   ├── cli-contract.md             # Contrato de RUNME.sh y subcomandos p6-pipeline
│   └── review-skill-contract.md    # Contrato de p6-frame-review y JSON de subagentes
└── tasks.md                        # Salida futura de /speckit-tasks
```

### Source Code (repository root)

```text
RUNME.sh                            # Punto de entrada único (nice 19, ionice -c3, uv --python 3.13 + CuPy)
sources.yml                         # Definición de eventos y fuentes
pyproject.toml                      # Paquete src/p6_pipeline, deps ligeras y script p6-pipeline
.gitignore                          # Excluye video/, frames/, relevant/, analysis/.build/
frames-wizard.py                    # Asistente interactivo legado (sin cambios)

src/p6_pipeline/
├── __init__.py
├── cli.py                          # CLI y despacho de subcomandos
├── models.py                       # Estructuras tipadas y parámetros por defecto
├── sources.py                      # Parser YAML 1.2 (ruamel.yaml), tiempos, slugs y errores con línea
├── state.py                        # Persistencia atómica (state.json, frames_manifest.json) y reanudación
├── trash.py                        # Lotes a gio trash, comprobación de binarios, GPU y espacio libre
├── ui.py                           # Salida Rich animada (TTY) y texto plano sin ANSI (no-TTY)
├── media.py                        # Descarga yt-dlp, probe ffprobe, bitrate efectivo y rechazo HLG
├── event_dedup.py                  # Huella GPU 1 fps (scale_cuda), ZNCC ±15 s y selección por detalle
├── frames.py                       # Extracción NVDEC/NVENC, dedup CuPy, limpieza CuPy y mejora OpenCL
├── mosaics.py                      # Mosaicos WebP 4x4 con etiquetas y exportación PNG de candidatos
├── review.py                       # review-status, record-triage, record-notes, collect-relevant
└── pdf.py                          # Generador Typst 16:9 y compilación a analysis/persona-6-analysis.pdf

.agents/skills/p6-frame-review/
└── SKILL.md                        # Skill de revisión para Antigravity y agentes .agents/skills/
.claude/skills/p6-frame-review/
└── SKILL.md                        # Copia sincronizada para Claude Code

analysis/
├── notes/                          # Registros JSON persistentes por fuente (en git)
└── persona-6-analysis.pdf          # Presentación PDF final (en git)

tests/
├── test_frames_wizard.py           # Test existente del asistente legado
├── test_sources.py                 # YAML 1.2, 2:10, sangrías, errores con línea, slugs
├── test_state.py                   # Transiciones de estado, reanudación y cambio de tramo
├── test_event_dedup.py             # Correlación ZNCC, desfases y desempate bitrate/resolución
├── test_frames_logic.py            # Agrupado dedup, umbrales de limpieza y cálculo de timestamps
├── test_mosaics_and_review.py      # Mosaicos, triaje, notas FR-022, cobertura 100 % y relevantes
├── test_pdf.py                     # Orden por evento/tiempo, omisión de secciones vacías y Typst
├── test_ui.py                      # Modo no-TTY sin códigos ANSI y resumen final
└── test_skill_sync.py              # Paridad byte a byte entre .agents/skills y .claude/skills
```

**Structure Decision**: Paquete Python único bajo `src/p6_pipeline/` instalado en modo editable con `uv` y expuesto como `p6-pipeline`, acompañado por `RUNME.sh` en la raíz del repositorio y la skill dual `p6-frame-review` en `.agents/skills/` y `.claude/skills/`. Separar la lógica pura (`sources`, `state`, `event_dedup`, `review`, `pdf`, `ui`) de los adaptadores GPU (`frames`, `media`) mantiene CI rápido y libre de dependencias CUDA mientras ejecuta todo el procesado pesado en la RTX 5070.

## Complexity Tracking

Sin violaciones de gates ni excepciones de arquitectura que justificar.
