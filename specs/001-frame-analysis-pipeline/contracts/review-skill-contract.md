# Contrato de la skill de revisión (`p6-frame-review`)

**Feature**: `001-frame-analysis-pipeline` | **Requisitos**: FR-019 a FR-029, SC-004 a SC-006

## 1. Ubicación y sincronización

La skill existe con el mismo contenido en dos ubicaciones para cubrir Claude Code y agentes compatibles con `.agents/skills/` (FR-019):

- `.agents/skills/p6-frame-review/SKILL.md`
- `.claude/skills/p6-frame-review/SKILL.md`

Un test unitario comprueba que ambos archivos existen y son byte a byte iguales.

## 2. Reglas del agente coordinador

1. **Cero imágenes en contexto principal (SC-006)**: el coordinador nunca abre mosaicos, PNG ni AVIF con herramientas de lectura de archivos o imágenes. Solo lee salidas JSON de `p6-pipeline` y respuestas JSON de subagentes.
2. **Solo fuentes preparadas (FR-020)**: antes de lanzar subagentes, el coordinador ejecuta `uv run p6-pipeline review-status --json`. Si Lauren pide revisar una fuente que figura en `incomplete_sources` o `error_sources`, la skill se niega y responde qué pasos faltan y que ejecute `./RUNME.sh`. Si todas las fuentes están incompletas, detiene la revisión.
3. **Respetar duplicados (FR-003a)**: el coordinador excluye cualquier fuente listada en `duplicate_sources` e informa en su resumen final cuál se usó en su lugar.
4. **Revisión incremental (FR-024)**: el coordinador envía a subagentes solo los `pending_frame_ids` devueltos por `review-status`. Si `pending_count == 0` para una fuente, la salta.
5. **Umbral configurable**: usa `min_relevance = 4` por defecto; si Lauren indica otro número al invocar la skill, lo pasa a `collect-relevant` y `build-pdf`.

## 3. Flujo en dos pasadas (FR-021, FR-021a, FR-021b)

### Pasada 1: Triaje por mosaicos

- El coordinador reparte `pending_mosaic_batches` (2 a 4 mosaicos por subagente, hasta 64 fotogramas) en paralelo usando el mecanismo de subagentes del entorno (`invoke_subagent` o `Agent`).
- Cada subagente abre solo sus mosaicos `.webp`, inspecciona los `pending_frame_ids` indicados y devuelve un objeto JSON estricto:

```json
{
  "candidates": ["000012", "000045"],
  "non_candidates": ["000001", "000004", "000008"]
}
```

- **Reglas de validación de Pasada 1**:
  - `candidates` y `non_candidates` no se solapan.
  - Su unión coincide con los `pending_frame_ids` asignados al lote (no se pierde ningún fotograma).
  - En caso de duda sobre texto pequeño, silueta o detalle borroso, el subagente lo clasifica como `candidate` para inspección a resolución completa.
- El coordinador guarda la respuesta en un archivo temporal y ejecuta `uv run p6-pipeline record-triage --event <event_slug> --source <source_key> --input <tmp.json> --json`, que persiste de inmediato los `non_candidates` en `analysis/notes/` y devuelve los lotes PNG para Pasada 2.

### Pasada 2: Análisis a resolución completa

- El coordinador reparte los lotes de candidatos PNG (5 a 8 fotogramas por subagente) en paralelo.
- Cada subagente abre solo sus archivos `.png` a resolución completa y devuelve un array JSON estricto de notas:

```json
[
  {
    "frame_id": "000012",
    "description": "Cartel verde sobre una estación de metro con dos siluetas al fondo.",
    "text_items": [
      {
        "text": "渋谷駅",
        "language": "ja",
        "legibility": "clear"
      },
      {
        "text": "2027 [ilegible]",
        "language": "en",
        "legibility": "partial"
      }
    ],
    "visible_text": "渋谷駅 / 2027 [ilegible]",
    "languages": ["ja", "en"],
    "translation_es": "Estación de Shibuya / 2027 [ilegible]",
    "relevance": 5,
    "reason": "Muestra una ubicación concreta (Shibuya) y una posible ventana de lanzamiento."
  }
]
```

### Reglas de validación de Pasada 2 (FR-022 y casos borde)

1. `description` y `reason` son cadenas no vacías en español (sin relleno, estilo directo).
2. `relevance` es un entero de `1` a `5` según esta rúbrica:
   - `5`: revelación mayor (fecha o ventana de salida, logo o título oficial, diálogo o cartel clave de lore, revelación clara de personaje o Persona).
   - `4`: pista relevante digna de diapositiva (personaje visible, escenario identificable, texto legible, emblema, interfaz o detalle de lore).
   - `3`: plano con contexto visual útil pero sin pistas ni texto nuevos.
   - `2`: plano secundario, borroso o de transición con poca información.
   - `1`: fotograma redundante o sin valor analítico.
3. Si el fotograma no tiene texto visible: `text_items: []`, `visible_text: null`, `languages: []`, `translation_es: null`.
4. Si hay texto en varios idiomas, `text_items` separa cada fragmento con su código ISO 639-1 (`ja`, `en`, `es`, `ko`, `zh`, `unknown`) y `languages` lista todos los idiomas presentes sin duplicados.
5. Si el texto está borroso o cortado, el subagente marca `legibility: "partial"` o `"uncertain"` y escribe `[ilegible]` donde no puede leer con seguridad, en vez de inventar palabras.
6. Si existe al menos un idioma distinto de `"es"` en `languages`, `translation_es` debe ser una cadena no vacía; si todo el texto está en español, `translation_es` es `null`.
7. El coordinador valida y fusiona cada lote con `uv run p6-pipeline record-notes --event <event_slug> --source <source_key> --input <tmp.json> --json`, que rellena `source_key`, `timestamp_seconds`, `timestamp_hms` y `reviewed_at` desde `frames_manifest.json` para evitar errores de transcripción de tiempos.

## 4. Copiado de relevantes y generación del PDF (FR-023, FR-026 a FR-029)

1. El coordinador ejecuta `uv run p6-pipeline collect-relevant --min-relevance <N> --json` y verifica que todos los fotogramas con `relevance >= N` quedan copiados en `relevant/`.
2. Si el total de fotogramas relevantes supera 15, el coordinador delega a un subagente por evento (pasando solo el JSON de notas relevantes, sin imágenes) la comprobación de claridad y longitud de textos para diapositivas (FR-029).
3. El coordinador ejecuta `uv run p6-pipeline build-pdf --min-relevance <N> --json` para compilar `analysis/persona-6-analysis.pdf`.
4. Al cerrar, el coordinador verifica `coverage_pct == 100.0` en `review-status` para todas las fuentes revisadas (SC-004) e informa a Lauren las rutas de `analysis/notes/`, `relevant/` y `analysis/persona-6-analysis.pdf`.
