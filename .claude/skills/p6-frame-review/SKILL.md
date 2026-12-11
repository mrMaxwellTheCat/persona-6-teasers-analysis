---
name: p6-frame-review
description: Revisa fotogramas preparados de teasers de Persona 6 usando subagentes en dos pasadas (mosaicos y candidatos a resolución completa), guarda notas persistentes, copia los fotogramas relevantes y genera la presentación PDF. Usar cuando Lauren pida analizar los fotogramas preparados tras ejecutar RUNME.sh.
---

# Revisión de fotogramas de Persona 6 en dos pasadas

Esta skill guía al agente coordinador para analizar los fotogramas preparados por `./RUNME.sh` ahorrando tokens mediante subagentes.

## Reglas obligatorias del coordinador

1. **Cero imágenes en tu contexto**: nunca abras archivos `.webp`, `.png` ni `.avif` con herramientas de lectura. Lee solo salidas JSON de `uv run p6-pipeline` y respuestas JSON de subagentes.
2. **Solo fuentes preparadas**: ejecuta primero `uv run p6-pipeline review-status --json`. Si Lauren pide revisar una fuente que figura en `incomplete_sources` o `error_sources`, niégate a revisarla, indica qué pasos faltan y pídele que ejecute `./RUNME.sh`. Si no queda ninguna fuente en `ready_sources`, para ahí.
3. **Excluir duplicados**: ignora toda fuente de `duplicate_sources` e informa al final cuál se usó en su lugar.
4. **Incrementalidad**: envía a subagentes solo los `pending_frame_ids` devueltos por `review-status`. Si `pending_count` es `0`, salta la fuente.
5. **Umbral de relevancia**: usa `4` por defecto. Si Lauren indica otro valor (1 a 5), pásalo a `collect-relevant` y `build-pdf`.

## Procedimiento

### 1. Consultar estado y lotes pendientes

```sh
uv run p6-pipeline review-status --json
```

Comprueba `ready_sources`, `incomplete_sources`, `duplicate_sources` y `error_sources`.

### 2. Pasada 1: triaje por mosaicos con subagentes en paralelo

Por cada fuente en `ready_sources` con `pending_count > 0`, reparte `pending_mosaic_batches` entre subagentes en paralelo (usa `invoke_subagent` en Antigravity o `Agent` en Claude Code).

Cada subagente recibe:
- Las rutas `.webp` de su lote (2 a 4 mosaicos).
- La lista exacta de `pending_frame_ids` que debe clasificar.
- Criterio de alto recuerdo: marca como `candidate` cualquier celda con texto, carteles, números, fechas, logos, personajes, siluetas, escenarios identificables, interfaz o detalles pequeños/borrosos que puedan contener texto o pistas. Marca como `non_candidate` el resto.
- Formato de respuesta obligatorio (JSON estricto, sin texto extra):

```json
{
  "candidates": ["000012", "000045"],
  "non_candidates": ["000001", "000004"]
}
```

Guarda cada respuesta en un archivo temporal y regístrala:

```sh
uv run p6-pipeline record-triage --event <event_slug> --source <source_key> --input <triage.json> --json
```

Este comando guarda los `non_candidates` como vistos en `analysis/notes/`, exporta solo los candidatos a PNG sin pérdida y devuelve `candidate_batches` para la Pasada 2.

### 3. Pasada 2: lectura a resolución completa con subagentes en paralelo

Reparte `candidate_batches` (5 a 8 PNG por subagente) en paralelo. Cada subagente abre sus PNG y devuelve un array JSON estricto con una entrada por fotograma:

```json
[
  {
    "frame_id": "000012",
    "description": "Cartel verde sobre una estación de metro con dos siluetas al fondo.",
    "text_items": [
      { "text": "渋谷駅", "language": "ja", "legibility": "clear" },
      { "text": "2027 [ilegible]", "language": "en", "legibility": "partial" }
    ],
    "visible_text": "渋谷駅 / 2027 [ilegible]",
    "languages": ["ja", "en"],
    "translation_es": "Estación de Shibuya / 2027 [ilegible]",
    "relevance": 5,
    "reason": "Muestra una ubicación concreta (Shibuya) y una posible ventana de lanzamiento."
  }
]
```

Reglas de cada nota:
- **Rúbrica de relevancia (1 a 5)**:
  - `5`: revelación mayor (fecha, logo, título, diálogo o cartel clave, revelación clara de personaje o Persona).
  - `4`: pista clara digna de diapositiva (texto legible, personaje, lugar reconocible, emblema, interfaz o detalle de lore).
  - `3`: contexto visual útil sin texto ni pistas nuevas.
  - `2`: plano secundario, borroso o de transición.
  - `1`: ruido o plano redundante.
- **Sin texto visible**: `text_items: []`, `visible_text: null`, `languages: []`, `translation_es: null`.
- **Varios idiomas**: separa cada fragmento en `text_items` con su código ISO 639-1 (`ja`, `en`, `es`, `ko`, `zh`, `unknown`) y lista todos los idiomas sin duplicados en `languages`.
- **Texto borroso o dudoso**: marca `legibility` como `partial` o `uncertain` y escribe `[ilegible]` donde no leas con seguridad. No inventes texto.
- **Traducción**: si hay algún idioma distinto de `es`, rellena `translation_es` en español; si todo está en español, pon `translation_es: null`.

Guarda y valida cada lote:

```sh
uv run p6-pipeline record-notes --event <event_slug> --source <source_key> --input <notes.json> --json
```

### 4. Copiar relevantes y generar la presentación PDF

1. Copia los fotogramas que alcanzan el umbral a `relevant/` sin mover los originales:
   ```sh
   uv run p6-pipeline collect-relevant --min-relevance 4 --json
   ```
2. Si el total de fotogramas relevantes supera 15, delega a un subagente por evento (pasando solo el JSON de notas relevantes, sin imágenes) la comprobación de claridad y longitud para que ningún texto desborde la diapositiva.
3. Compila la presentación PDF 16:9:
   ```sh
   uv run p6-pipeline build-pdf --min-relevance 4 --json
   ```
4. Confirma cobertura del 100 % con `uv run p6-pipeline review-status --json` e informa a Lauren de las rutas de `analysis/notes/`, `relevant/` y `analysis/persona-6-analysis.pdf`.
