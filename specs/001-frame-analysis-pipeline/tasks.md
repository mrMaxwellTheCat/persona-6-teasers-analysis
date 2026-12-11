# Tasks: Pipeline de análisis de teasers

**Input**: Design documents from `/specs/001-frame-analysis-pipeline/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/`, `quickstart.md`

**Organization**: Tareas agrupadas por historia de usuario para implementar y probar cada incremento de forma independiente.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Ejecutable en paralelo (archivos distintos, sin dependencia directa).
- **[Story]**: Historia de usuario (`[US1]`, `[US2]`, `[US3]`, `[US4]`) solo en fases de historia.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Inicializar el paquete Python, dependencias ligeras compatibles con CI y reglas de `.gitignore`.

- [X] T001 Crear la estructura de paquete `src/p6_pipeline/__init__.py` según `plan.md`
- [X] T002 Configurar `[build-system]` (`hatchling`), dependencias ligeras (`pillow`, `rich`, `ruamel.yaml`, sin `numpy` ni `cupy`) y punto de entrada `p6-pipeline` en `pyproject.toml`
- [X] T003 [P] Actualizar `.gitignore` añadiendo `relevant/` y `analysis/.build/` y manteniendo `analysis/notes/` y `analysis/persona-6-analysis.pdf` en git
- [X] T004 Sincronizar el entorno virtual y `uv.lock` ejecutando `uv sync`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Infraestructura base obligatoria antes de cualquier historia de usuario.

- [X] T005 Definir constantes del pipeline, excepciones y modelos tipados (`EventSpec`, `SourceSpec`, `ValidationIssue`) en `src/p6_pipeline/models.py`
- [X] T006 [P] Implementar utilidades de baja prioridad (`nice 19`, `ionice -c3`), borrado seguro por lotes con `gio trash`, comprobación de binarios/GPU y espacio en disco en `src/p6_pipeline/trash.py` (FR-010, FR-017, SC-007)
- [X] T007 [P] Implementar carga YAML 1.2 con `ruamel.yaml`, validación completa con números de línea y normalización de tiempos/slugs en `src/p6_pipeline/sources.py`, aplicando las reglas de `data-model.md` para `EventSpec.name`, `EventSpec.date`, `EventSpec.event_slug`, `EventSpec.sources`, `SourceSpec.url`, `SourceSpec.start_seconds`, `SourceSpec.end_seconds`, `SourceSpec.video_key`, `SourceSpec.trim_tag` y `SourceSpec.source_key` (FR-001, FR-002, FR-003, FR-004, FR-012)
- [X] T008 [P] Implementar persistencia JSON atómica (`tmp` + `os.replace`), rutas canónicas y gestión de estado en `src/p6_pipeline/state.py`, respetando `data-model.md` para `SourceState.status`, `SourceState.duplicate_of`, `SourceState.steps`, `StepState.status` y `FrameManifest` (FR-011, FR-013, FR-018)
- [X] T009 [P] Implementar `RichReporter` (colores, spinners, barras de progreso y tabla resumen en TTY) y `PlainReporter` (texto plano sin códigos ANSI ni `\r` en no-TTY) en `src/p6_pipeline/ui.py` (FR-006, FR-007, FR-008, SC-003)
- [X] T010 [P] Crear pruebas unitarias de `sources.py` (`start: 2:10`, fechas, sangrías, errores con línea, claves YouTube y cambio de tramo) en `tests/test_sources.py`
- [X] T011 [P] Crear pruebas unitarias de salida TTY/no-TTY y códigos CLI en `tests/test_ui.py`

**Checkpoint**: Base lista. Las historias de usuario pueden avanzar sobre estos módulos.

---

## Phase 3: User Story 1 - Preparar los fotogramas de todas las fuentes con un solo comando (Priority: P1) MVP

**Goal**: Ejecutar `./RUNME.sh` sin preguntas para validar `sources.yml`, descargar cada vídeo o tramo, descartar vídeos duplicados en cada evento, extraer fotogramas en GPU, deduplicar, limpiar, mejorar sin IA y generar mosaicos WebP.

**Independent Test**: Con un `sources.yml` válido, `./RUNME.sh` prepara todas las fuentes sin preguntas, muestra progreso en color y termina con resumen y aviso para el agente.

- [X] T012 [P] [US1] Implementar sondeo remoto `yt-dlp`, descarga por tramos, sondeo `ffprobe`, rechazo de HDR HLG y cálculo de bitrate efectivo en `src/p6_pipeline/media.py`, poblando `data-model.md` `DownloadedVideo.video_bitrate_bps`, `DownloadedVideo.color_transfer` y `DownloadedVideo.is_hdr10` (FR-003a, FR-009)
- [X] T013 [P] [US1] Implementar huella visual GPU 1 fps (`scale_cuda=32:18`), correlación ZNCC con desfase `±15 s` y selección de ganador por bitrate y resolución en `src/p6_pipeline/event_dedup.py`, cumpliendo `data-model.md` `VideoFingerprint.active_mask` y `VideoFingerprint.luma_base64` (FR-003a)
- [X] T014 [P] [US1] Implementar extracción NVDEC/NVENC con `tonemap_opencl`, registro de marcas de tiempo, deduplicado CuPy (`16 px`/`240 px`, I-frames), limpieza CuPy de negros/blancos/fundidos y mejora OpenCL (`nlmeans_opencl` + `unsharp_opencl`) en `src/p6_pipeline/frames.py`, poblando `data-model.md` `FrameEntry.frame_id`, `FrameEntry.source_timestamp_seconds`, `FrameEntry.source_timestamp_hms`, `FrameEntry.is_keyframe`, `FrameEntry.disposition` y `FrameEntry.enhanced` (FR-010, FR-014, FR-015, FR-016, FR-017)
- [X] T015 [P] [US1] Implementar generación de mosaicos WebP 4x4 etiquetados y exportación PNG sin pérdida de candidatos en `src/p6_pipeline/mosaics.py`, cumpliendo `data-model.md` `MosaicIndex.grid_cols`, `MosaicIndex.grid_rows` y `MosaicSheet.frame_ids` (FR-021a)
- [X] T016 [US1] Implementar el despacho CLI (`validate`, `run`, `build-mosaics`), aislamiento de errores por fuente y mensaje final de traspaso al agente en `src/p6_pipeline/cli.py` (FR-005, FR-008, FR-009, FR-018, FR-025, SC-001)
- [X] T017 [US1] Crear el punto de entrada ejecutable `RUNME.sh` con `nice -n 19 ionice -c3 uv run --python 3.13 --with numpy --with 'cupy-cuda13x[ctk]' p6-pipeline run "$@"` y comprobación de `uv` (FR-005, FR-010, FR-025)
- [X] T018 [P] [US1] Crear pruebas unitarias de ZNCC, desfases y desempate bitrate/resolución en `tests/test_event_dedup.py`
- [X] T019 [P] [US1] Crear pruebas unitarias de lógica pura de fotogramas (`plan_dedup_groups`, `compute_source_timestamps`, `is_blank_or_fade`) en `tests/test_frames_logic.py`

**Checkpoint**: User Story 1 operativa y verificable de forma independiente.

---

## Phase 4: User Story 2 - Repetir sin rehacer lo que ya está hecho (Priority: P1)

**Goal**: Detectar pasos completados y vídeos ya descargados, reanudar tras interrupciones sin dar carpetas a medias por buenas y aislar cambios de tramo.

**Independent Test**: Dos ejecuciones consecutivas con el mismo `sources.yml` saltan todos los pasos en la segunda pasada sin descargar bytes; un estado `in_progress` se recupera trasheando parciales; cambiar `start`/`end` genera un `source_key` distinto.

- [X] T020 [US2] Completar la lógica de salto por paso completado, caché compartida de `video/sources/<source_key>/` entre eventos, recuperación de `in_progress` mediante `gio trash` y reanudación idempotente de `dedup_plan.json` en `src/p6_pipeline/state.py` y `src/p6_pipeline/cli.py` (FR-011, FR-012, FR-013, SC-002)
- [X] T021 [P] [US2] Crear pruebas unitarias de máquina de estados, saltos, recuperación de `in_progress` con `gio trash` simulado y cambio de tramo en `tests/test_state.py`

**Checkpoint**: User Stories 1 y 2 completas e independientes.

---

## Phase 5: User Story 3 - Revisión de los fotogramas por un agente con subagentes (Priority: P2)

**Goal**: Exponer subcomandos deterministas y la skill dual `p6-frame-review` para revisar solo fuentes preparadas en dos pasadas (mosaicos y candidatos PNG) sin cargar imágenes en el agente coordinador, guardando 100 % de notas y copiando relevantes a `relevant/`.

**Independent Test**: Con fotogramas preparados sintéticos, `review-status`, `record-triage`, `record-notes` y `collect-relevant` logran cobertura 100 %, rechazan fuentes incompletas con código 4 y copian los fotogramas con `relevance >= 4` sin alterar `prepared/`.

- [X] T022 [US3] Implementar `review_status`, `record_triage`, `record_notes` y `collect_relevant` en `src/p6_pipeline/review.py`, validando las reglas de `data-model.md` para `ReviewRegistry.notes`, `FrameNote.frame_id`, `FrameNote.status`, `FrameNote.description`, `FrameNote.text_items`, `FrameNote.visible_text`, `FrameNote.languages`, `FrameNote.translation_es`, `FrameNote.relevance`, `FrameNote.reason`, `TextSnippet.text`, `TextSnippet.language` y `TextSnippet.legibility` (FR-020, FR-021a, FR-021b, FR-022, FR-023, FR-024, SC-004, SC-006)
- [X] T023 [US3] Conectar los subcomandos `review-status`, `record-triage`, `record-notes` y `collect-relevant` en `src/p6_pipeline/cli.py` con códigos de salida del contrato CLI (FR-020, FR-023, FR-024)
- [X] T024 [P] [US3] Crear la skill de revisión en dos pasadas `.agents/skills/p6-frame-review/SKILL.md` siguiendo `contracts/review-skill-contract.md` (FR-019, FR-020, FR-021, FR-021a, FR-021b, FR-022, FR-023, FR-024, FR-025, FR-029, SC-006)
- [X] T025 [P] [US3] Crear la copia sincronizada `.claude/skills/p6-frame-review/SKILL.md` idéntica byte a byte a `.agents/skills/p6-frame-review/SKILL.md` (FR-019)
- [X] T026 [P] [US3] Crear pruebas de mosaicos, triaje, validación de notas FR-022, guarda de fuente incompleta, incrementalidad y copia a `relevant/` en `tests/test_mosaics_and_review.py`
- [X] T027 [P] [US3] Crear prueba de sincronización y frontmatter entre `.agents/skills/p6-frame-review/SKILL.md` y `.claude/skills/p6-frame-review/SKILL.md` en `tests/test_skill_sync.py`

**Checkpoint**: User Story 3 completa y verificada.

---

## Phase 6: User Story 4 - Documento final con lo relevante (Priority: P3)

**Goal**: Compilar una presentación PDF 16:9 ordenada por fecha de evento, vídeo y marca de tiempo, con imagen, descripción, texto original, traducción y omisión limpia de apartados vacíos.

**Independent Test**: Con notas relevantes sintéticas (con texto japonés y sin texto), `p6-pipeline build-pdf` genera `presentation.typ` sin bloques vacíos y compila un PDF válido con `typst`.

- [X] T028 [US4] Implementar la ordenación de notas relevantes, generación de Typst 16:9 con escape seguro y omisión de apartados vacíos, y compilación con `typst compile` en `src/p6_pipeline/pdf.py` (FR-026, FR-027, FR-028, SC-005)
- [X] T029 [US4] Conectar el subcomando `build-pdf` en `src/p6_pipeline/cli.py` (FR-026, FR-027, FR-028)
- [X] T030 [P] [US4] Crear pruebas de ordenación cronológica, exclusión de duplicados, omisión de apartados vacíos, escape Typst y compilación PDF real en `tests/test_pdf.py`

**Checkpoint**: User Story 4 completa y verificada.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Documentación, higiene de repositorio y validación de extremo a extremo.

- [X] T031 [P] Actualizar `README.md` y `AGENTS.md` con el flujo `./RUNME.sh`, `sources.yml`, `p6-pipeline` y la skill `p6-frame-review`
- [X] T032 Ejecutar la validación completa de `quickstart.md`: `uv run ruff check .`, `uv run pytest -v`, `uv run p6-pipeline validate --sources sources.yml --json`, `uv run p6-pipeline review-status --json`, `bash -n RUNME.sh` y comprobar que `frames-wizard.py`, `video/game-awards.mkv` y `frames/game-awards/` siguen intactos

---

## Dependencies & Execution Order

- **Phase 1 (Setup)** -> **Phase 2 (Foundational)** -> **Phase 3 (US1)** -> **Phase 4 (US2)** -> **Phase 5 (US3)** -> **Phase 6 (US4)** -> **Phase 7 (Polish)**.
- Dentro de Phase 2, T006..T011 pueden avanzar en paralelo tras T005.
- Dentro de Phase 3, T012..T015 y T018..T019 pueden avanzar en paralelo antes de integrar `cli.py` (T016) y `RUNME.sh` (T017).
- Dentro de Phase 5, T024..T027 pueden avanzar en paralelo junto a T022..T023.

## Parallel Example: User Story 1

```text
T012 src/p6_pipeline/media.py
T013 src/p6_pipeline/event_dedup.py
T014 src/p6_pipeline/frames.py
T015 src/p6_pipeline/mosaics.py
```

## Implementation Strategy

1. Completar Setup y Foundational para tener `sources.py`, `state.py`, `trash.py` y `ui.py` probados.
2. Entregar US1 + US2 (MVP del pipeline de preparación e idempotencia).
3. Entregar US3 (revisión en dos pasadas con subagentes y skill dual).
4. Entregar US4 (presentación PDF 16:9 con Typst) y pasar la batería final de verificación.

---

## Phase 8: Convergence

- [X] T033 Send partial download staging files to `gio trash` instead of `unlink` in `src/p6_pipeline/state.py` and `src/p6_pipeline/media.py` per FR-017 / SC-007 (partial)
- [X] T034 Enforce non-empty `languages` when `text_items` is non-empty in `src/p6_pipeline/review.py` and add unit test in `tests/test_mosaics_and_review.py` per FR-022 (partial)
- [X] T035 Deduplicate identical `source_key` entries within the same event cleanly without overwriting state entries in `src/p6_pipeline/cli.py` per contracts/sources-schema.md (partial)
