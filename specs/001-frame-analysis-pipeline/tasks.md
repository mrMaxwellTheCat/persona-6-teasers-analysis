# Tasks: Pipeline de análisis de teasers

**Input**: Design documents from `/specs/001-frame-analysis-pipeline/`

**Prerequisites**: `plan.md`, `spec.md`, `research.md`, `data-model.md`, `contracts/`, `quickstart.md`

**Tests**: Se incluyen pruebas unitarias y de integración sin GPU en `tests/` para mantener verde CI (`.github/workflows/ci.yml`) y validar cada historia de forma independiente.

**Organization**: Tareas agrupadas por historia de usuario en orden de prioridad (`P1`, `P2`, `P3`) para habilitar implementación y verificación independientes.

## Format: `[ID] [P?] [Story] Description`

- **[P]**: Ejecutable en paralelo (archivos distintos, sin dependencia sobre tareas incompletas).
- **[Story]**: Etiqueta de historia (`[US1]`, `[US2]`, `[US3]`, `[US4]`) solo en fases de historia de usuario.
- Toda tarea incluye la ruta exacta del archivo objetivo.

## Path Conventions

- Proyecto único: paquete bajo `src/p6_pipeline/`, pruebas en `tests/`, punto de entrada `RUNME.sh` y skills sincronizadas en `.agents/skills/p6-frame-review/` y `.claude/skills/p6-frame-review/`.

---

## Phase 1: Setup (Shared Infrastructure)

**Purpose**: Inicializar el paquete Python, las dependencias ligeras compatibles con CI y las reglas de `.gitignore`.

- [ ] T001 Crear la estructura base del paquete en `src/p6_pipeline/__init__.py` según `plan.md`
- [ ] T002 Configurar `[build-system]` (`hatchling`), dependencias ligeras (`pillow`, `rich`, `ruamel.yaml`, sin `numpy` ni `cupy-cuda13x`) y el script `p6-pipeline` en `pyproject.toml`
- [ ] T003 [P] Actualizar `.gitignore` añadiendo `relevant/` y `analysis/.build/`, manteniendo `analysis/notes/` y `analysis/persona-6-analysis.pdf` dentro de git
- [ ] T004 Sincronizar el entorno virtual editable y `uv.lock` ejecutando `uv sync` sobre `pyproject.toml`

---

## Phase 2: Foundational (Blocking Prerequisites)

**Purpose**: Infraestructura base obligatoria antes de implementar cualquier historia de usuario.

- [ ] T005 Definir constantes del pipeline, parámetros por defecto, excepciones (`SourcesValidationError`, `MissingDependencyError`, `PreconditionError`, `MediaError`) y dataclasses (`EventSpec`, `SourceSpec`, `ValidationIssue`) en `src/p6_pipeline/models.py`
- [ ] T006 [P] Implementar prioridad mínima (`nice 19`, `ionice -c3`), envío seguro por lotes a `gio trash`, comprobación de espacio en disco y verificación de binarios/GPU en `src/p6_pipeline/trash.py` (FR-010, FR-017, SC-007)
- [ ] T007 [P] Implementar carga YAML 1.2 con `ruamel.yaml`, validación completa con números de línea y normalización de tiempos/slugs en `src/p6_pipeline/sources.py` según `contracts/sources-schema.md`, aplicando las reglas de `data-model.md` para `EventSpec.name`, `EventSpec.date`, `EventSpec.event_slug`, `EventSpec.order_index`, `EventSpec.line`, `EventSpec.sources`, `SourceSpec.event_slug`, `SourceSpec.source_index`, `SourceSpec.url`, `SourceSpec.start_raw`, `SourceSpec.end_raw`, `SourceSpec.start_seconds`, `SourceSpec.end_seconds`, `SourceSpec.video_key`, `SourceSpec.trim_tag`, `SourceSpec.source_key` y `SourceSpec.line` (FR-001, FR-002, FR-003, FR-004, FR-012)
- [ ] T008 [P] Implementar escrituras JSON atómicas (`tmp` + `os.replace`), rutas canónicas (`video/sources/`, `frames/events/`, `relevant/`, `analysis/notes/`) y gestión de estado en `src/p6_pipeline/state.py`, cumpliendo `data-model.md` para `SourceState.schema_version`, `SourceState.event_name`, `SourceState.event_date`, `SourceState.event_slug`, `SourceState.source_key`, `SourceState.url`, `SourceState.status`, `SourceState.duplicate_of`, `SourceState.duplicate_similarity`, `SourceState.duplicate_reason`, `SourceState.error_step`, `SourceState.error_message`, `SourceState.steps`, `SourceState.counts`, `SourceState.params`, `SourceState.updated_at`, `StepState.status`, `StepState.started_at`, `StepState.completed_at` y `StepState.detail` (FR-011, FR-013, FR-018)
- [ ] T009 [P] Implementar `RichReporter` (colores por estado, spinners, barras de progreso y tabla resumen en TTY) y `PlainReporter` (texto plano sin códigos ANSI ni retorno de carro en no-TTY) en `src/p6_pipeline/ui.py` (FR-006, FR-007, FR-008, SC-003)
- [ ] T010 [P] Crear pruebas unitarias de carga YAML 1.2 (`start: 2:10`), fechas, sangrías, errores con línea, claves de vídeo y cambio de tramo en `tests/test_sources.py`
- [ ] T011 [P] Crear pruebas unitarias de salida no-TTY sin ANSI y códigos de salida CLI de `validate` en `tests/test_ui.py`

**Checkpoint**: Base lista. Las historias de usuario pueden comenzar.

---

## Phase 3: User Story 1 - Preparar los fotogramas de todas las fuentes con un solo comando (Priority: P1) MVP

**Goal**: Ejecutar `./RUNME.sh` sin preguntas para validar `sources.yml`, descargar vídeos o tramos, detectar vídeos duplicados dentro de cada evento en GPU, extraer fotogramas, deduplicar, limpiar vacíos/fundidos, mejorar en OpenCL sin IA y generar mosaicos WebP.

**Independent Test**: Con un `sources.yml` válido, `./RUNME.sh` procesa las fuentes sin preguntas, muestra evento/vídeo/paso/progreso en color y cierra con resumen por fuente e instrucciones para invocar la revisión con el agente.

### Tests for User Story 1

- [ ] T012 [P] [US1] Crear pruebas unitarias de correlación ZNCC con desfases `±15 s`, exclusión de negros y desempate por bitrate y resolución en `tests/test_event_dedup.py` (FR-003a)
- [ ] T013 [P] [US1] Crear pruebas unitarias de lógica pura de fotogramas (`plan_dedup_groups`, `compute_source_timestamps`, `is_blank_or_fade`) en `tests/test_frames_logic.py` (FR-014, FR-015)

### Implementation for User Story 1

- [ ] T014 [P] [US1] Implementar sondeo remoto `yt-dlp`, descarga por tramos con `gio trash` sobre `.staging/`, sondeo `ffprobe`, rechazo de HDR HLG y cálculo de bitrate efectivo en `src/p6_pipeline/media.py`, poblando `data-model.md` para `DownloadedVideo.schema_version`, `DownloadedVideo.source_key`, `DownloadedVideo.url`, `DownloadedVideo.video_id`, `DownloadedVideo.title`, `DownloadedVideo.uploader`, `DownloadedVideo.video_path`, `DownloadedVideo.full_duration_seconds`, `DownloadedVideo.clip_duration_seconds`, `DownloadedVideo.section_start_seconds`, `DownloadedVideo.section_end_seconds`, `DownloadedVideo.codec_name`, `DownloadedVideo.width`, `DownloadedVideo.height`, `DownloadedVideo.pix_fmt`, `DownloadedVideo.color_transfer`, `DownloadedVideo.is_hdr10`, `DownloadedVideo.fps`, `DownloadedVideo.video_bitrate_bps`, `DownloadedVideo.bitrate_source` y `DownloadedVideo.downloaded_at` (FR-003a, FR-009, FR-017)
- [ ] T015 [P] [US1] Implementar huella visual GPU 1 fps (`scale_cuda=32:18`), comparación ZNCC con desfase `±15 s` y selección de ganador por detalle en `src/p6_pipeline/event_dedup.py`, cumpliendo `data-model.md` para `VideoFingerprint.schema_version`, `VideoFingerprint.source_key`, `VideoFingerprint.sample_fps`, `VideoFingerprint.width`, `VideoFingerprint.height`, `VideoFingerprint.frame_count`, `VideoFingerprint.active_mask` y `VideoFingerprint.luma_base64` (FR-003a)
- [ ] T016 [P] [US1] Implementar extracción NVDEC/NVENC con `tonemap_opencl`, registro de marcas de tiempo, deduplicado CuPy (`16 px`/`240 px`, I-frames), limpieza CuPy de negros/blancos/fundidos y mejora OpenCL (`nlmeans_opencl` + `unsharp_opencl`) en `src/p6_pipeline/frames.py`, poblando `data-model.md` para `FrameManifest.schema_version`, `FrameManifest.event_slug`, `FrameManifest.source_key`, `FrameManifest.video_title`, `FrameManifest.section_start_seconds`, `FrameManifest.frames`, `FrameEntry.frame_id`, `FrameEntry.frame_number`, `FrameEntry.pts_seconds`, `FrameEntry.source_timestamp_seconds`, `FrameEntry.source_timestamp_hms`, `FrameEntry.is_keyframe`, `FrameEntry.disposition`, `FrameEntry.merged_from`, `FrameEntry.clean_metrics` y `FrameEntry.enhanced` (FR-010, FR-014, FR-015, FR-016, FR-017, SC-007)
- [ ] T017 [P] [US1] Implementar generación de mosaicos WebP 4x4 etiquetados y exportación PNG sin pérdida de candidatos en `src/p6_pipeline/mosaics.py`, cumpliendo `data-model.md` para `MosaicIndex.schema_version`, `MosaicIndex.event_slug`, `MosaicIndex.source_key`, `MosaicIndex.grid_cols`, `MosaicIndex.grid_rows`, `MosaicIndex.tile_width`, `MosaicIndex.tile_height`, `MosaicIndex.mosaics`, `MosaicSheet.mosaic_id`, `MosaicSheet.path` y `MosaicSheet.frame_ids` (FR-021a)
- [ ] T018 [US1] Implementar el despacho CLI (`validate`, `run`, `build-mosaics`), colapso de `source_key` repetidos en un evento, aislamiento de errores por fuente y aviso final para el agente en `src/p6_pipeline/cli.py` según `contracts/cli-contract.md` (FR-005, FR-006, FR-007, FR-008, FR-009, FR-018, FR-025, SC-001, SC-003)
- [ ] T019 [US1] Crear el punto de entrada ejecutable `RUNME.sh` con `nice -n 19 ionice -c3 uv run --python 3.13 --with numpy --with 'cupy-cuda13x[ctk]' p6-pipeline run "$@"` y comprobación de `uv` (FR-005, FR-010, FR-025, SC-001)

**Checkpoint**: User Story 1 funcional y verificable de forma independiente (MVP).

---

## Phase 4: User Story 2 - Repetir sin rehacer lo que ya está hecho (Priority: P1)

**Goal**: Saltar pasos completados y vídeos ya descargados, recuperar ejecuciones cortadas enviando parciales a `gio trash` y aislar cambios de tramo mediante `source_key`.

**Independent Test**: Relanzar el pipeline sobre el mismo `sources.yml` salta todos los pasos sin descargar bytes; un paso en estado `in_progress` se recupera trasheando parciales; cambiar `start`/`end` genera una carpeta distinta sin mezclar fotogramas.

### Tests for User Story 2

- [ ] T020 [P] [US2] Crear pruebas unitarias de salto por paso, caché compartida `video/sources/<source_key>/`, recuperación de `in_progress` con `gio trash` simulado y reversión de marca `duplicate` en `tests/test_state.py` (FR-011, FR-012, FR-013, SC-002)

### Implementation for User Story 2

- [ ] T021 [US2] Implementar `is_download_cached`, `is_step_complete`, `recover_interrupted_step` (con `gio trash` para descargas, extracción, mejora y mosaicos parciales) y `clear_duplicate_mark` en `src/p6_pipeline/state.py` (FR-011, FR-012, FR-013, FR-017)
- [ ] T022 [US2] Integrar el salto de pasos completados, la reutilización de descargas entre eventos y la reanudación de `in_progress` y `dedup_plan.json` en `src/p6_pipeline/cli.py` (FR-011, FR-012, FR-013, SC-002)

**Checkpoint**: User Stories 1 y 2 operativas e independientes.

---

## Phase 5: User Story 3 - Revisión de los fotogramas por un agente con subagentes (Priority: P2)

**Goal**: Proveer los subcomandos deterministas y la skill dual `p6-frame-review` para revisar solo fuentes preparadas en dos pasadas mediante subagentes, sin abrir imágenes en el coordinador, guardando 100 % de notas y copiando relevantes a `relevant/`.

**Independent Test**: Sobre fotogramas preparados sintéticos, `review-status`, `record-triage`, `record-notes` y `collect-relevant` rechazan fuentes incompletas con código 4, alcanzan cobertura 100 % en `analysis/notes/`, omiten ya revisados en repeticiones y copian `relevance >= 4` a `relevant/` sin alterar `prepared/`.

### Tests for User Story 3

- [ ] T023 [P] [US3] Crear pruebas de mosaicos, triaje de Pasada 1, validación de notas de Pasada 2 (incluyendo traducción obligatoria y `languages` no vacío), guarda de fuente incompleta, incrementalidad y copia a `relevant/` en `tests/test_mosaics_and_review.py` (FR-020, FR-021a, FR-021b, FR-022, FR-023, FR-024, SC-004)
- [ ] T024 [P] [US3] Crear prueba de sincronización byte a byte y frontmatter entre `.agents/skills/p6-frame-review/SKILL.md` y `.claude/skills/p6-frame-review/SKILL.md` en `tests/test_skill_sync.py` (FR-019)

### Implementation for User Story 3

- [ ] T025 [US3] Implementar `review_status`, `record_triage`, `record_notes` y `collect_relevant` en `src/p6_pipeline/review.py` según `contracts/cli-contract.md` y `contracts/review-skill-contract.md`, validando `data-model.md` para `ReviewRegistry.schema_version`, `ReviewRegistry.event_name`, `ReviewRegistry.event_date`, `ReviewRegistry.event_slug`, `ReviewRegistry.source_key`, `ReviewRegistry.url`, `ReviewRegistry.video_title`, `ReviewRegistry.prepared_frame_count`, `ReviewRegistry.notes`, `ReviewRegistry.updated_at`, `FrameNote.frame_id`, `FrameNote.source_key`, `FrameNote.timestamp_seconds`, `FrameNote.timestamp_hms`, `FrameNote.status`, `FrameNote.description`, `FrameNote.text_items`, `FrameNote.visible_text`, `FrameNote.languages`, `FrameNote.translation_es`, `FrameNote.relevance`, `FrameNote.reason`, `FrameNote.reviewed_at`, `TextSnippet.text`, `TextSnippet.language` y `TextSnippet.legibility` (FR-020, FR-021a, FR-021b, FR-022, FR-023, FR-024, SC-004, SC-006)
- [ ] T026 [US3] Conectar los subcomandos `review-status`, `record-triage`, `record-notes` y `collect-relevant` con códigos de salida del contrato en `src/p6_pipeline/cli.py` (FR-020, FR-023, FR-024)
- [ ] T027 [P] [US3] Crear la skill de revisión en dos pasadas `.agents/skills/p6-frame-review/SKILL.md` siguiendo `contracts/review-skill-contract.md` (FR-019, FR-020, FR-021, FR-021a, FR-021b, FR-022, FR-023, FR-024, FR-025, FR-029, SC-006)
- [ ] T028 [P] [US3] Crear la copia sincronizada `.claude/skills/p6-frame-review/SKILL.md` idéntica byte a byte a `.agents/skills/p6-frame-review/SKILL.md` (FR-019)

**Checkpoint**: User Story 3 completa y verificada.

---

## Phase 6: User Story 4 - Documento final con lo relevante (Priority: P3)

**Goal**: Compilar la presentación PDF 16:9 ordenada por fecha de evento, vídeo y marca de tiempo, con una diapositiva por fotograma relevante y omisión limpia de apartados vacíos.

**Independent Test**: Con notas relevantes sintéticas (con texto japonés traducido y sin texto), `build-pdf` excluye fuentes duplicadas, ordena por fecha y tiempo, omite los bloques vacíos de texto/traducción en `presentation.typ` y compila un PDF válido con `typst`.

### Tests for User Story 4

- [ ] T029 [P] [US4] Crear pruebas de ordenación por evento y tiempo, exclusión de duplicados, omisión de apartados vacíos, escape Typst y compilación PDF real en `tests/test_pdf.py` (FR-026, FR-027, FR-028, SC-005)

### Implementation for User Story 4

- [ ] T030 [US4] Implementar recopilación ordenada, generación de Typst 16:9 con escape seguro y omisión de apartados vacíos, y compilación con `typst compile` en `src/p6_pipeline/pdf.py` (FR-026, FR-027, FR-028, SC-005)
- [ ] T031 [US4] Conectar el subcomando `build-pdf` en `src/p6_pipeline/cli.py` (FR-026, FR-027, FR-028)

**Checkpoint**: User Story 4 completa y verificada.

---

## Phase 7: Polish & Cross-Cutting Concerns

**Purpose**: Documentación del proyecto y validación global de `quickstart.md`.

- [ ] T032 [P] Actualizar la documentación de uso y comandos en `README.md` y `AGENTS.md`
- [ ] T033 Ejecutar la batería de validación de `specs/001-frame-analysis-pipeline/quickstart.md` (`uv run ruff check .`, `uv run pytest -v`, `uv run p6-pipeline validate --sources sources.yml --json`, `uv run p6-pipeline review-status --json`, `bash -n RUNME.sh`) y comprobar que `frames-wizard.py`, `video/game-awards.mkv` y `frames/game-awards/` siguen intactos

---

## Dependencies & Execution Order

### Phase Dependencies

- **Phase 1 (Setup)**: sin dependencias, inicia primero.
- **Phase 2 (Foundational)**: depende de Phase 1 y bloquea todas las historias de usuario.
- **Phase 3 (US1)** y **Phase 4 (US2)**: dependen de Phase 2; US2 integra saltos y recuperación sobre los flujos de US1.
- **Phase 5 (US3)**: depende de Phase 2 y consume los artefactos preparados de US1 (`state.json`, `frames_manifest.json`, `mosaics/`).
- **Phase 6 (US4)**: depende de Phase 5 (consume `analysis/notes/*.json` y `relevant/`).
- **Phase 7 (Polish)**: depende de completar las historias deseadas.

### User Story Dependencies

- **US1 (P1)**: ejecutable tras Phase 2, entrega el MVP completo de preparación GPU.
- **US2 (P1)**: extiende `state.py` y `cli.py` tras US1 para garantizar reanudación e idempotencia.
- **US3 (P2)**: se prueba con fixtures preparados sin necesitar descargas reales de US1.
- **US4 (P3)**: se prueba con notas sintéticas sin necesitar una ejecución previa de agentes.

### Within Each User Story

- Escribir pruebas unitarias antes o junto a la implementación del módulo.
- Completar modelos y módulos de servicio antes de cablear subcomandos en `src/p6_pipeline/cli.py`.
- Confirmar el checkpoint de cada historia antes de pasar a la siguiente.

### Parallel Opportunities

- Phase 2: `T006`, `T007`, `T008`, `T009`, `T010`, `T011` trabajan en archivos distintos tras `T005`.
- Phase 3 (US1): `T012`, `T013`, `T014`, `T015`, `T016`, `T017` corren en paralelo antes de integrar `T018` y `T019`.
- Phase 5 (US3): `T023`, `T024`, `T027`, `T028` corren en paralelo junto a `T025`.

---

## Parallel Examples

### User Story 1

```text
T012 tests/test_event_dedup.py
T013 tests/test_frames_logic.py
T014 src/p6_pipeline/media.py
T015 src/p6_pipeline/event_dedup.py
T016 src/p6_pipeline/frames.py
T017 src/p6_pipeline/mosaics.py
```

### User Story 2

```text
T020 tests/test_state.py
```

### User Story 3

```text
T023 tests/test_mosaics_and_review.py
T024 tests/test_skill_sync.py
T027 .agents/skills/p6-frame-review/SKILL.md
T028 .claude/skills/p6-frame-review/SKILL.md
```

### User Story 4

```text
T029 tests/test_pdf.py
```

---

## Implementation Strategy

### MVP First (User Story 1 Only)

1. Completar Phase 1 (Setup) y Phase 2 (Foundational).
2. Completar Phase 3 (US1) para sustituir el flujo interactivo por `./RUNME.sh`.
3. Validar con `uv run ruff check .`, `uv run pytest` y `uv run p6-pipeline validate --sources sources.yml --json`.

### Incremental Delivery

1. Setup + Foundational: base validada y sin GPU en CI.
2. US1 (MVP): preparación desatendida en GPU con mosaicos WebP.
3. US2: salto de pasos, caché compartida y recuperación ante cortes.
4. US3: revisión en dos pasadas con subagentes y copia a `relevant/`.
5. US4: presentación PDF 16:9 con Typst y cierre en Phase 7.

### Parallel Team Strategy

1. Completar Phases 1 y 2 en conjunto.
2. Repartir en paralelo US1 (`media.py`, `event_dedup.py`, `frames.py`, `mosaics.py`), US3 (`review.py`, skills) y US4 (`pdf.py`), integrando al final en `src/p6_pipeline/cli.py`.

---

## Notes

- `[P]` marca archivos independientes sin conflictos entre sí.
- Toda restricción de campo se cita desde `data-model.md` con `Entity.field` sin duplicar texto innecesario.
- Mantener intactos `frames-wizard.py`, `video/game-awards.mkv` y `frames/game-awards/`.
