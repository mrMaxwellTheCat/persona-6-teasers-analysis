# Modelo de datos: Pipeline de análisis de teasers

**Branch**: `001-frame-analysis-pipeline` | **Fecha**: 2026-12-11 | **Spec**: [spec.md](spec.md)

## 1. Mapa de directorios y frontera de git

Todas las rutas nuevas viven bajo subdirectorios dedicados para no tocar `video/game-awards.mkv` ni `frames/game-awards/`. Los identificadores de carpeta siguen minúsculas ASCII en `kebab-case`.

```text
video/
├── game-awards.mkv                        # Existente, no se toca (fuera de git)
└── sources/                               # Caché compartida de vídeos (fuera de git)
    └── <source_key>/
        ├── video.mkv                      # Vídeo o tramo descargado
        ├── download.json                  # Metadatos de yt-dlp + ffprobe + bitrate efectivo
        └── fingerprint.json               # Huella visual 1 fps (32x18) normalizada

frames/
├── game-awards/                           # Existente, no se toca (fuera de git)
└── events/                                # Salida ordenada por evento (fuera de git)
    └── <event_slug>/                      # Ej.: 2026-06-07-xbox-games-showcase
        └── <source_key>/                  # Ej.: yt-CL-q0HgfMOY__full
            ├── state.json                 # Estado de pasos, errores o duplicado
            ├── frames_manifest.json       # Catálogo de fotogramas y marcas de tiempo
            ├── dedup_plan.json            # Plan persistido antes de mover descartes a papelera
            ├── raw/                       # Fotogramas extraídos, tras dedup y limpieza (.avif)
            ├── prepared/                  # Fotogramas mejorados listos para revisión (.avif)
            ├── mosaics/                   # Mosaicos de primera pasada (.webp) + mosaics_index.json
            └── candidates/                # Candidatos de segunda pasada decodificados (.png)

relevant/                                  # Copias de fotogramas relevantes (fuera de git)
└── <event_slug>/
    └── <source_key>/
        └── <frame_id>_<hh>h<mm>m<ss>s.png

analysis/                                  # Resultados de análisis
├── notes/                                 # EN GIT: un JSON por fuente revisada
│   └── <event_slug>__<source_key>.json
├── persona-6-analysis.pdf                 # EN GIT: presentación PDF final
└── .build/                                # FUERA DE GIT: presentation.typ e imágenes temporales
```

### Reglas de `.gitignore`

- Fuera de git: `video/`, `frames/`, `relevant/`, `analysis/.build/`.
- En git: `sources.yml`, `RUNME.sh`, `src/`, `tests/`, `.agents/skills/p6-frame-review/`, `.claude/skills/p6-frame-review/`, `analysis/notes/*.json`, `analysis/persona-6-analysis.pdf`.

---

## 2. Entidades y campos

### 2.1 `EventSpec` (leído de `sources.yml`)

| Campo | Tipo | Obligatorio | Validación |
|---|---|---|---|
| `name` | `str` | Sí | Texto no vacío tras `strip()` (clave YAML `event`). |
| `date` | `str` | Sí | Formato `AAAA/MM/DD` que corresponda a una fecha real del calendario. |
| `event_slug` | `str` | Derivado | `<AAAA-MM-DD>-<slug_ascii_kebab(name)>`. Único en el archivo. |
| `order_index` | `int` | Derivado | Posición 0-based en `sources.yml` para desempates. |
| `line` | `int` | Derivado | Número de línea 1-based en `sources.yml`. |
| `sources` | `list[SourceSpec]` | Sí | Lista con al menos una fuente. |

### 2.2 `SourceSpec` (leído de `sources.yml`)

| Campo | Tipo | Obligatorio | Validación |
|---|---|---|---|
| `event_slug` | `str` | Derivado | Referencia al `EventSpec` padre. |
| `source_index` | `int` | Derivado | Posición 0-based dentro de `event.sources`. |
| `url` | `str` | Sí | URL `http://` o `https://` válida (desde cadena suelta o clave `link`). |
| `start_raw` | `str \| None` | No | Texto original de `start` si aparece. |
| `end_raw` | `str \| None` | No | Texto original de `end` si aparece. |
| `start_seconds` | `float \| None` | Derivado | Segundos `>= 0`. `None` indica inicio del vídeo. |
| `end_seconds` | `float \| None` | Derivado | Segundos `> 0`. Si existen ambos, `start_seconds < end_seconds`. |
| `video_key` | `str` | Derivado | `yt-<id11>` para URLs de YouTube; `url-<sha256[:12]>` para el resto. |
| `trim_tag` | `str` | Derivado | `full` si no hay tramo; `from-<hms>-to-<hms_o_end>` si hay `start` o `end`. |
| `source_key` | `str` | Derivado | `<video_key>__<trim_tag>`. Cambiar `start` o `end` cambia `source_key` (FR-012). |
| `line` | `int` | Derivado | Línea 1-based de la fuente en `sources.yml`. |

### 2.3 `DownloadedVideo` (`video/sources/<source_key>/download.json`)

| Campo | Tipo | Descripción |
|---|---|---|
| `schema_version` | `int` | `1`. |
| `source_key` | `str` | Identificador `<video_key>__<trim_tag>`. |
| `url` | `str` | URL descargada. |
| `video_id` | `str` | ID reportado por `yt-dlp`. |
| `title` | `str` | Título del vídeo en el canal de origen. |
| `uploader` | `str \| None` | Canal o autor. |
| `video_path` | `str` | Ruta relativa al repo (`video/sources/<source_key>/video.mkv`). |
| `full_duration_seconds` | `float` | Duración original del vídeo remoto. |
| `clip_duration_seconds` | `float` | Duración real del MKV local (`ffprobe`). |
| `section_start_seconds` | `float` | Inicio solicitado del tramo (`0.0` si es vídeo entero). |
| `section_end_seconds` | `float \| None` | Fin solicitado del tramo (`None` si llega hasta el final). |
| `codec_name` | `str` | Códec de vídeo (`av1`, `vp9`, `h264`, etc.). |
| `width` | `int` | Ancho en píxeles. |
| `height` | `int` | Alto en píxeles. |
| `pix_fmt` | `str` | Formato de píxel (`yuv420p`, `yuv420p10le`, etc.). |
| `color_transfer` | `str` | Transferencia (`bt709`, `smpte2084`, `arib-std-b67`, etc.). |
| `is_hdr10` | `bool` | `color_transfer == "smpte2084"`. |
| `fps` | `float` | Fotogramas por segundo (`r_frame_rate` evaluado). |
| `video_bitrate_bps` | `int` | Bitrate efectivo de vídeo para comparar detalle (FR-003a). |
| `bitrate_source` | `str` | Origen del dato: `ytdlp_vbr`, `stream_bit_rate`, `stream_bps_tag` o `format_minus_audio`. |
| `downloaded_at` | `str` | Marca ISO-8601 UTC. |

### 2.4 `VideoFingerprint` (`video/sources/<source_key>/fingerprint.json`)

| Campo | Tipo | Descripción |
|---|---|---|
| `schema_version` | `int` | `1`. |
| `source_key` | `str` | Identificador de la fuente. |
| `sample_fps` | `float` | `1.0`. |
| `width` | `int` | `32`. |
| `height` | `int` | `18`. |
| `frame_count` | `int` | Número de muestras de 1 fps extraídas. |
| `active_mask` | `list[bool]` | `True` en segundos con desviación típica de luma `>= 3.0`. |
| `luma_base64` | `str` | Matriz `uint8` (`frame_count * 32 * 18` bytes) codificada en base64. |

### 2.5 `SourceState` (`frames/events/<event_slug>/<source_key>/state.json`)

| Campo | Tipo | Descripción |
|---|---|---|
| `schema_version` | `int` | `1`. |
| `event_name` | `str` | Nombre del evento en `sources.yml`. |
| `event_date` | `str` | Fecha `AAAA/MM/DD`. |
| `event_slug` | `str` | Slug del evento. |
| `source_key` | `str` | Identificador `<video_key>__<trim_tag>`. |
| `url` | `str` | URL original. |
| `status` | `str` | `pending`, `in_progress`, `ready`, `duplicate` o `error`. |
| `duplicate_of` | `str \| None` | `source_key` de la fuente elegida cuando `status == "duplicate"`. |
| `duplicate_similarity` | `float \| None` | ZNCC medio que justificó la marca de duplicado. |
| `duplicate_reason` | `str \| None` | Explicación legible de por qué se eligió la otra fuente. |
| `error_step` | `str \| None` | Paso donde ocurrió el fallo (`download`, `extract`, etc.). |
| `error_message` | `str \| None` | Motivo claro del error en español. |
| `steps` | `dict[str, StepState]` | Estado de cada paso: `download`, `fingerprint`, `extract`, `dedup`, `clean`, `enhance`, `mosaics`. |
| `counts` | `dict[str, int]` | Contadores: `extracted`, `after_dedup`, `after_clean`, `prepared`, `mosaics`. |
| `params` | `dict` | Parámetros usados (`qp: 40`, `fine: 5.0`, `coarse_ratio: 0.3`, `window: 8`, `nlmeans_s: 1.5`, `unsharp_la: 0.4`, `clean_std_max: 3.0`, `clean_range_max: 12.0`). |
| `updated_at` | `str` | Marca ISO-8601 UTC. |

Cada entrada de `steps[name]` contiene:

| Campo | Tipo | Valores |
|---|---|---|
| `status` | `str` | `pending`, `in_progress`, `completed`, `skipped_duplicate`, `error`. |
| `started_at` | `str \| None` | Marca ISO-8601 UTC. |
| `completed_at` | `str \| None` | Marca ISO-8601 UTC. |
| `detail` | `str \| None` | Resumen breve del paso (ej. `"1420 -> 418 fotogramas"`). |

### 2.6 `FrameManifest` y `PreparedFrame` (`frames_manifest.json`)

| Campo | Tipo | Descripción |
|---|---|---|
| `schema_version` | `int` | `1`. |
| `event_slug` | `str` | Slug del evento. |
| `source_key` | `str` | Clave de la fuente. |
| `video_title` | `str` | Título del vídeo. |
| `section_start_seconds` | `float` | Desplazamiento aplicado si los PTS del MKV empiezan en cero. |
| `frames` | `list[FrameEntry]` | Un registro por fotograma extraído (ordenado por `frame_number`). |

Cada `FrameEntry`:

| Campo | Tipo | Descripción |
|---|---|---|
| `frame_id` | `str` | Cadena de 6 dígitos (`"000001"`). |
| `frame_number` | `int` | Índice 1-based en orden de paquetes. |
| `pts_seconds` | `float` | `pts_time` del paquete dentro del MKV local. |
| `source_timestamp_seconds` | `float` | Segundo real en el vídeo de origen. |
| `source_timestamp_hms` | `str` | Formato legible `MM:SS` (o `H:MM:SS` si `>= 3600 s`). |
| `is_keyframe` | `bool` | `True` si el paquete tiene flag `"K"`. |
| `disposition` | `str` | `kept`, `exact_dup`, `near_dup_iframe`, `near_dup_merged`, `cleaned_blank`, `cleaned_fade`. |
| `merged_from` | `list[str]` | Lista de `frame_id` promediados en este fotograma (vacía si no es promedio). |
| `clean_metrics` | `dict \| None` | `{"y_std": float, "content_range": float}` rellenado en el paso `clean`. |
| `enhanced` | `bool` | `True` cuando existe `prepared/<frame_id>.avif` verificado. |

### 2.7 `MosaicIndex` (`mosaics/mosaics_index.json`)

| Campo | Tipo | Descripción |
|---|---|---|
| `schema_version` | `int` | `1`. |
| `event_slug` | `str` | Slug del evento. |
| `source_key` | `str` | Clave de la fuente. |
| `grid_cols` | `int` | `4`. |
| `grid_rows` | `int` | `4`. |
| `tile_width` | `int` | `480`. |
| `tile_height` | `int` | `270`. |
| `mosaics` | `list[MosaicSheet]` | Lista ordenada de mosaicos generados. |

Cada `MosaicSheet`:

| Campo | Tipo | Descripción |
|---|---|---|
| `mosaic_id` | `str` | `"mosaic-001"`, `"mosaic-002"`, ... |
| `path` | `str` | Ruta relativa al repo (`frames/events/.../mosaics/mosaic-001.webp`). |
| `frame_ids` | `list[str]` | Hasta 16 `frame_id` en orden fila-columna (izquierda a derecha, arriba a abajo). |

### 2.8 `ReviewRegistry`, `FrameNote` y `TextSnippet` (`analysis/notes/<event_slug>__<source_key>.json`)

Archivo versionado en git. Almacena todas las notas de una fuente.

| Campo | Tipo | Descripción |
|---|---|---|
| `schema_version` | `int` | `1`. |
| `event_name` | `str` | Nombre del evento. |
| `event_date` | `str` | Fecha `AAAA/MM/DD`. |
| `event_slug` | `str` | Slug del evento. |
| `source_key` | `str` | Clave de la fuente. |
| `url` | `str` | URL del vídeo. |
| `video_title` | `str` | Título del vídeo. |
| `prepared_frame_count` | `int` | Total de fotogramas preparados de esta fuente. |
| `notes` | `dict[str, FrameNote]` | Mapa indexado por `frame_id` (`"000001"`). |
| `updated_at` | `str` | Marca ISO-8601 UTC. |

Cada `FrameNote`:

| Campo | Tipo | Obligatorio | Validación |
|---|---|---|---|
| `frame_id` | `str` | Sí | 6 dígitos, debe existir en `frames_manifest.json` con `disposition == "kept"`. |
| `source_key` | `str` | Sí | Coincide con la fuente padre. |
| `timestamp_seconds` | `float` | Sí | Tomado de `frames_manifest.json`. |
| `timestamp_hms` | `str` | Sí | Formato legible `MM:SS` o `H:MM:SS`. |
| `status` | `str` | Sí | `reviewed_non_candidate` (FR-021b) o `reviewed_candidate` (FR-022). |
| `description` | `str` | Sí | Resumen breve en español. Para `reviewed_non_candidate`: `"Visto en mosaico, no candidato"`. |
| `text_items` | `list[TextSnippet]` | Sí | Lista vacía si no hay texto visible o si es `reviewed_non_candidate`. |
| `visible_text` | `str \| None` | Sí | Transcripción fiel unificada o `null` si no hay texto. |
| `languages` | `list[str]` | Sí | Códigos ISO 639-1 (`"ja"`, `"en"`, `"es"`, `"unknown"`) o lista vacía. |
| `translation_es` | `str \| None` | Sí | Traducción al español si hay texto en idioma distinto del español; `null` en caso contrario. |
| `relevance` | `int` | Sí | Entero `1..5` (`1` para `reviewed_non_candidate`). |
| `reason` | `str` | Sí | Motivo de la puntuación en español. |
| `reviewed_at` | `str` | Sí | Marca ISO-8601 UTC. |

Cada `TextSnippet`:

| Campo | Tipo | Descripción |
|---|---|---|
| `text` | `str` | Texto tal cual aparece (usa `[ilegible]` para partes no legibles). |
| `language` | `str` | Código ISO 639-1 (`"ja"`, `"en"`, `"es"`, `"unknown"`). |
| `legibility` | `str` | `"clear"`, `"partial"` o `"uncertain"`. |

---

## 3. Relaciones entre entidades

```mermaid
erDiagram
    EVENT_SPEC ||--|{ SOURCE_SPEC : "contiene"
    SOURCE_SPEC }o--|| DOWNLOADED_VIDEO : "usa (compartido por source_key)"
    DOWNLOADED_VIDEO ||--o| VIDEO_FINGERPRINT : "calcula"
    SOURCE_SPEC ||--|| SOURCE_STATE : "rastrea"
    SOURCE_STATE ||--o| FRAME_MANIFEST : "genera"
    FRAME_MANIFEST ||--|{ FRAME_ENTRY : "enumera"
    FRAME_MANIFEST ||--o| MOSAIC_INDEX : "agrupa en"
    SOURCE_STATE ||--o| REVIEW_REGISTRY : "se revisa en"
    REVIEW_REGISTRY ||--o{ FRAME_NOTE : "registra"
    FRAME_NOTE ||--o{ TEXT_SNIPPET : "extrae"
    FRAME_NOTE ||--o| RELEVANT_FRAME : "copia si relevance >= umbral"
    REVIEW_REGISTRY }o--|| PRESENTATION_PDF : "compila en"
```

---

## 4. Transiciones de estado y reanudación

### 4.1 Máquina de estados de `SourceState.status`

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> in_progress : inicia descarga o paso pendiente
    in_progress --> duplicate : event_dedup encuentra fuente con mas detalle
    in_progress --> error : fallo de red, HLG, disco o GPU
    in_progress --> ready : todos los pasos completados
    error --> in_progress : nueva ejecucion reintenta desde el paso fallido
    duplicate --> in_progress : la fuente ganadora ya no esta en sources.yml
    ready --> duplicate : entra una fuente nueva del mismo evento con mas detalle
```

### 4.2 Reglas de salto y recuperación ante cortes (FR-011, FR-012, FR-013)

1. **Escrituras atómicas**: todo archivo JSON (`download.json`, `state.json`, `frames_manifest.json`, `dedup_plan.json`, `mosaics_index.json`, `analysis/notes/*.json`) se escribe primero en `<archivo>.tmp` en el mismo directorio y se reemplaza con `os.replace()`.
2. **Paso `completed`**: si `steps[name].status == "completed"` y los artefactos mínimos del paso existen en disco, el pipeline marca el paso como saltado sin ejecutar trabajo pesado.
3. **Paso `in_progress` tras corte**:
   - `download`: elimina el archivo temporal parcial en `.staging/` (no es un vídeo terminado) y vuelve a descargar.
   - `extract`: envía cualquier fotograma parcial en `raw/` o `raw/.staging/` a `gio trash` y reextrae el vídeo limpio.
   - `dedup`: si existe `dedup_plan.json`, reanuda aplicando solo los archivos aún presentes en `raw/`; si no existe, `raw/` sigue intacto y repite la medición GPU.
   - `clean`: evalúa solo los archivos aún presentes en `raw/`, trashea los que caigan bajo el umbral y actualiza `frames_manifest.json`.
   - `enhance`: envía a `gio trash` cualquier salida parcial en `prepared/.staging/` o `prepared/` y ejecuta la mejora completa desde `raw/`.
   - `mosaics`: envía a `gio trash` mosaicos parciales y regenera los WebP faltantes desde `prepared/`.
4. **Cambio de tramo (FR-012)**: editar `start` o `end` cambia `source_key`, creando un directorio nuevo sin mezclar fotogramas del tramo anterior.
5. **Revisión incremental (FR-024)**: `review-status` calcula `pending_frame_ids = prepared_frame_ids - set(registry.notes.keys())`. Un fotograma con `status == "reviewed_non_candidate"` o `status == "reviewed_candidate"` no vuelve a enviarse a subagentes.
