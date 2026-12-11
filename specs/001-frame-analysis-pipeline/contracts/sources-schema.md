# Contrato de `sources.yml`

**Feature**: `001-frame-analysis-pipeline` | **Requisitos**: FR-001, FR-002, FR-003, FR-004

## Estructura esperada

El archivo raíz es una secuencia YAML 1.2 de eventos. La sangría puede variar entre bloques si sigue siendo YAML válido.

```yaml
- event: XBOX games showcase
  date: 2026/06/07
  sources:
    - https://www.youtube.com/watch?v=CL-q0HgfMOY
    - https://www.youtube.com/watch?v=fTrUOHJf0tc
- event: The Game Awards 2026
  date: 2026/12/11
  sources:
    - link: https://www.youtube.com/watch?v=DxDmDGZkick
      start: 2:10
    - link: https://www.youtube.com/watch?v=example1234
      start: 1:05:30
      end: 1:08:45
```

## Reglas de validación

1. **Nivel raíz**: lista no vacía de mapas YAML.
2. **Claves permitidas en cada evento**: `event`, `date`, `sources`. Cualquier otra clave produce error de validación.
   - `event`: cadena no vacía tras eliminar espacios externos.
   - `date`: cadena con formato `AAAA/MM/DD` que represente una fecha válida del calendario (ej. `2026/02/30` falla).
   - `sources`: lista no vacía.
3. **Cada elemento de `sources`**:
   - **Forma corta**: cadena con URL `http://` o `https://` y host no vacío. Equivale a `{link: <url>, start: null, end: null}`.
   - **Forma objeto**: mapa con clave obligatoria `link` y claves opcionales `start`, `end`. Cualquier otra clave (ej. `strat`, `url`) produce error.
4. **Formato de marcas de tiempo (`start`, `end`)**:
   - El cargador usa YAML 1.2 (`ruamel.yaml` en modo `rt`), por lo que `2:10` sin comillas se lee como la cadena `"2:10"` y no como entero sexagesimal.
   - Formatos válidos:
     - Segundos directos (cadena o número): `45`, `7.5`, `"90"`.
     - Minutos y segundos: `m:ss` o `mm:ss.fff` con `0 <= ss < 60` (ej. `2:10`, `02:10.5`, `125:00`).
     - Horas, minutos y segundos: `h:mm:ss` o `h:mm:ss.fff` con `0 <= mm < 60` y `0 <= ss < 60`.
   - Valores negativos o con minutos/segundos `>= 60` en formato con dos puntos producen error.
   - Si existen `start` y `end`, se exige `start < end`.
5. **Unicidad de eventos**: dos eventos con igual `event_slug` (`<AAAA-MM-DD>-<slug>`) producen error indicando ambas líneas.
6. **Duplicados exactos de fuente dentro del mismo evento**: dos entradas con igual `source_key` en el mismo evento se colapsan con aviso o se marcan como duplicadas sin descargar dos veces.

## Formato de errores de validación (FR-004)

La validación recorre el archivo entero antes de descargar ningún byte. Si falla, escribe en `stderr` cada error con línea, evento, fuente y campo, y devuelve código de salida `2`:

```text
Error en sources.yml:
  - línea 11 | evento 'The Game Awards 2026' | fuente #1 | campo 'start': marca de tiempo no válida '2:75' (usa s, m:ss o h:mm:ss)
  - línea 15 | evento 'Nintendo Direct 2026' | fuente #1 | campo 'strat': campo no reconocido (permitidos: link, start, end)
```

Si la sintaxis YAML está rota (sangría inválida, clave duplicada, comillas sin cerrar), informa la línea exacta de `MarkedYAMLError.problem_mark.line + 1` y el detalle del parser antes de salir con código `2`.
