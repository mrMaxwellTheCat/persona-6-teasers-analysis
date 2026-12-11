# Decisiones técnicas: Pipeline de análisis de teasers

**Branch**: `001-frame-analysis-pipeline` | **Fecha**: 2026-12-11 | **Spec**: [spec.md](spec.md)

Este documento resuelve cada decisión técnica del plan a partir de la documentación oficial y pruebas directas en la máquina objetivo (Linux x86_64, NVIDIA GeForce RTX 5070 con 12 GiB de VRAM, `ffmpeg` 9.0.3, `yt-dlp` 2026.12.06, `typst` 0.15.1, `uv` 0.13.13).

## 1. Empaquetado Python, dependencias GPU y compatibilidad con CI

- **Decision**: Estructurar la lógica como paquete instalable bajo `src/p6_pipeline/` con punto de entrada `p6-pipeline` en `pyproject.toml`. Incluir solo dependencias ligeras y portables (`rich`, `ruamel.yaml`, `pillow`) en `[project.dependencies]`. Mantener `numpy` y `cupy-cuda13x[ctk]` fuera de `pyproject.toml`; `RUNME.sh` los inyecta en tiempo de ejecución con `nice -n 19 ionice -c3 uv run --python 3.13 --with numpy --with 'cupy-cuda13x[ctk]' p6-pipeline run "$@"`.
- **Rationale**:
  - `cupy-cuda13x` 14.2.0 no publica wheels para Python 3.15 (`cp315`), que es la versión activa en `.python-version`. Sus wheels cubren `cp310` a `cp314`, y la máquina ya tiene `cpython-3.13.18` y la wheel `cp313` en la caché de `uv`.
  - El workflow de GitHub Actions (`.github/workflows/ci.yml`) ejecuta `uv run ruff check .` y `uv run pytest` en `ubuntu-latest` sin GPU. Dejar `numpy` y `cupy-cuda13x[ctk]` fuera de `pyproject.toml` respeta la convención de `AGENTS.md` y permite que CI resuelva el entorno en segundos.
  - Los subcomandos que usa la skill de revisión (`review-status`, `build-mosaics`, `record-triage`, `record-notes`, `collect-relevant`, `build-pdf`) no requieren CuPy y arrancan al instante con `uv run p6-pipeline`.
  - `frames-wizard.py` queda intacto y su test `tests/test_frames_wizard.py` sigue pasando.
- **Alternatives considered**:
  - *Añadir un extra `[project.optional-dependencies] gpu` y bajar `.python-version` a `3.13`*: contamina `uv.lock` con los paquetes NVIDIA CUDA solo para `linux_x86_64`, rompe la convención de `AGENTS.md` y exige restringir `requires-python` en el proyecto entero.
  - *Meter todo el pipeline en un único script PEP 723 como `frames-wizard.py`*: dificulta importar módulos desde `pytest`, impide aislar la lógica pura del código GPU y complica los subcomandos para la skill del agente.

## 2. Lectura y validación de `sources.yml`

- **Decision**: Usar `ruamel.yaml` (`YAML(typ="rt")`, especificación YAML 1.2) para leer `sources.yml` y validar el archivo entero antes de descargar nada.
- **Rationale**:
  - En YAML 1.1 (`PyYAML`), un valor sin comillas como `start: 2:10` (presente en la línea 11 del `sources.yml` actual) se convierte en el entero sexagesimal `130`. YAML 1.2 eliminó los sexagesimales: `ruamel.yaml` conserva `"2:10"` como cadena y mantiene las fechas `2026/06/07` como texto.
  - El modo round-trip (`typ="rt"`) adjunta a cada evento, fuente y clave el número de línea exacto (`.lc.line + 1`, `.lc.item(i)[0] + 1`, `.lc.key(k)[0] + 1`), lo que permite cumplir FR-004 indicando línea, evento, índice de fuente y campo.
  - `ruamel.yaml` rechaza claves duplicadas (`DuplicateKeyError`) y errores de sangría (`MarkedYAMLError`) con `problem_mark.line + 1`.
  - Acepta también valores numéricos en `start` y `end` (segundos) junto a las cadenas `s`, `m:ss` y `h:mm:ss`, exigiendo minutos y segundos menores que 60 en formato con dos puntos y `start < end` cuando ambos están definidos.
- **Alternatives considered**:
  - *`PyYAML` con `safe_load`*: aplica YAML 1.1, convierte `2:10` en `int(130)` (enmascarando errores como distinguir `130` segundos de `2:10`) y no conserva números de línea en el árbol resultante.
  - *`strictyaml`*: menos mantenido, más lento y añade una capa de esquemas rígida frente a las entradas mixtas (URL suelta u objeto) que exige FR-002.

## 3. Interfaz de terminal con progreso, color y modo sin TTY

- **Decision**: Usar `rich` (`Console`, `Progress` con `SpinnerColumn`, `BarColumn`, `MofNCompleteColumn`, `TimeElapsedColumn`, `TimeRemainingColumn`, `Table` y `Panel`). Detectar TTY con `console.is_terminal`; en salida interactiva usar paneles, barras animadas y estilos por estado (en curso azul/cian, listo verde, saltado gris/cian, duplicado amarillo, error rojo). Cuando stdout no es TTY, desactivar las barras vivas y emitir líneas planas con marca de tiempo y estado sin códigos ANSI.
- **Rationale**:
  - `Rich` ya detecta `isatty()`, `NO_COLOR`, `FORCE_COLOR` y `TTY_COMPATIBLE` en `Console.is_terminal`.
  - En modo no interactivo (redirección a archivo o log), un registrador plano dedicado evita líneas duplicadas de refresco de barras y garantiza salida limpia sin secuencias de escape (FR-007).
  - La barra de descarga se alimenta parseando las líneas `--newline` de `yt-dlp`, la extracción y mejora parseando `frame=<N>` de `ffmpeg -progress pipe:1 -nostats`, y los pasos CuPy actualizando la tarea tras cada fotograma.
- **Alternatives considered**:
  - *Códigos ANSI manuales como en `frames-wizard.py`*: difícil mantener barras simultáneas de progreso global y paso actual, animaciones fluidas, ETA y tabla resumen bien alineada.
  - *`tqdm`*: menos expresivo para tablas resumen, paneles por evento y spinners temáticos.

## 4. Detección de vídeos duplicados dentro de un mismo evento (FR-003a)

- **Decision**: Ejecutar la deduplicación entre fuentes de un mismo evento tras el paso `download` y antes de `extract`. Para cada vídeo descargado de un evento con dos o más fuentes válidas, calcular en GPU una huella visual temporal de 1 fps (`32x18` luma en NV12 mediante `ffmpeg -hwaccel cuda -hwaccel_output_format cuda ... -vf "fps=1,scale_cuda=32:18:format=nv12,hwdownload,format=nv12"`). Comparar pares del mismo evento con correlación cruzada normalizada de media cero (ZNCC) permitiendo desplazamientos de `-15` a `+15` segundos. Agrupar coincidencias (`mean_zncc >= 0.90` y al menos 75 % de fotogramas no planos con `zncc >= 0.85` cubriendo al menos 60 % del vídeo más corto) y elegir la fuente de mayor calidad según FR-003a: mayor bitrate efectivo de vídeo y, a igualdad, mayor resolución (`width * height`), desempatando por `fps` y orden en `sources.yml`.
- **Rationale**:
  - Probado en la RTX 5070 sobre `video/game-awards.mkv`: `scale_cuda=32:18:format=nv12` extrae 1 fps en GPU en menos de un segundo por tráiler.
  - ZNCC sobre luma `32x18` normalizada por fotograma resiste recodificaciones (AV1 frente a VP9 o H.264), cambios de resolución (1080p frente a 4K) y diferencias de rango HDR10/SDR.
  - La ventana de desplazamiento `±15 s` tolera cartelas de ESRB, intros de canal o pantallas finales distintas entre subidas de Atlus, Xbox o IGN.
  - Ignorar fotogramas casi planos (`std < 3.0`) evita falsos positivos entre vídeos distintos con pantallas negras largas.
  - Ejecutar la comprobación tras `download` y antes de `extract` ahorra minutos de extracción, deduplicado y mejora sobre las fuentes duplicadas.
  - Como `ffprobe` en MKV no siempre rellena `stream.bit_rate` (verificado en `video/game-awards.mkv`, que solo expone `format.bit_rate`), el bitrate efectivo de vídeo toma en orden: `vbr` reportado por `yt-dlp` en bps, `stream.bit_rate`, `stream.tags.BPS` y por último `format.bit_rate` descontando el bitrate de audio si consta.
- **Alternatives considered**:
  - *Comparar solo títulos o duraciones desde `yt-dlp`*: falla con títulos distintos entre canales y con diferencias de 2 a 5 segundos por cartelas de clasificación o suscripción.
  - *Comparar miniaturas de YouTube*: inviable, cada canal sube una miniatura personalizada.
  - *Detectar duplicados después de extraer todos los fotogramas*: desperdicia disco y minutos de GPU en fuentes que luego se descartan.

## 5. Preservación de marcas de tiempo, deduplicado, limpieza y mejora en GPU

- **Decision**:
  - **Extracción y marcas de tiempo**: Consultar `ffprobe -select_streams v:0 -show_entries packet=pts_time,flags -of csv=p=0` una sola vez sin decodificar. Registrar por cada fotograma su número (1..N), `pts_seconds`, `source_timestamp_seconds` (sumando el inicio del tramo cuando el MKV corta con marcas reiniciadas cerca de cero) e indicador de I-frame (`"K" in flags`). Codificar los fotogramas con `av1_nvenc` (`-preset p7 -tune hq -rc constqp -qp 40`) y `tonemap_opencl` en HDR10, rechazando HLG (`arib-std-b67`) con error explícito por fuente.
  - **Deduplicado (FR-014)**: Mantener intacto el criterio validado de `frames-wizard.py`: hash `blake2b` para duplicados exactos (conservando I-frame), seguido de medición NV12 en CuPy con bloques finos de `16 px` (`FINE = 5.0`), bloques gruesos de `240 px` (`COARSE_RATIO = 0.3`) y ventana `WINDOW = 8`. Guardar el plan de deduplicado antes de tocar archivos y enviar los descartes a `gio trash` en lotes de hasta 500 rutas para evitar miles de invocaciones.
  - **Limpieza de fotogramas vacíos o fundidos (FR-015)**: Evaluar los fotogramas supervivientes en CuPy calculando la desviación típica global de luma (`y_std`) y el rango máximo-mínimo sobre medias de bloques `8x8` en luma (`4x4` en croma). Descartar a `gio trash` solo los fotogramas con `y_std < 3.0` y `content_range < 12.0` (escala 0..255).
  - **Mejora sin IA (FR-016)**: Procesar todos los fotogramas limpios en una única llamada GPU de `ffmpeg` con demuxer `concat` usando OpenCL: `format=yuv420p,hwupload,nlmeans_opencl=s=1.5:p=5:r=9,unsharp_opencl=lx=3:ly=3:la=0.4:ca=0,hwdownload,format=yuv420p,format=nv12` hacia `av1_nvenc` (QP 40), conservando los tags de color BT.709 y renombrando cada salida a su número de fotograma original dentro de `prepared/`.
- **Rationale**:
  - La cadena OpenCL `nlmeans_opencl` + `unsharp_opencl` sobre `yuv420p` y salida `av1_nvenc` pasó la prueba directa en la RTX 5070 con código 0 y sin avisos (`nlmeans_opencl` rechaza `nv12`, por eso se convierte a `yuv420p` antes de `hwupload` y de nuevo a `nv12` tras `hwdownload`).
  - `nlmeans_opencl` (fuerza suave `s=1.5`) atenúa artefactos de compresión sin inventar píxeles; `unsharp_opencl` (`la=0.4`, radio `3x3`, croma `ca=0`) realza bordes de texto y carteles sin crear halos ni ruido de color.
  - El umbral de limpieza basado en bloques `8x8` elimina negros puros, blancos puros y fundidos uniformes de cualquier color sin descartar nunca una pantalla negra con un logo pequeño o texto blanco.
  - Conservar los fotogramas tras limpieza en `raw/` y escribir los mejorados en `prepared/` garantiza reanudación limpia y permite ajustar parámetros de mejora sin volver a decodificar el vídeo.
- **Alternatives considered**:
  - *`bilateral_cuda`*: aunque funciona en GPU, suaviza menos que Non-Local Means sobre ruido de bloques AV1/VP9 y requiere combinar un segundo filtro en CPU o subir de nuevo a OpenCL para nitidez.
  - *Filtros CPU (`hqdn3d`, `cas`, `unsharp`)*: incumplen la preferencia por GPU en trabajo pesado y saturan CPU en 4K.
  - *Invocar un `ffmpeg` por fotograma*: multiplica la sobrecarga de inicializar OpenCL/CUDA cientos de veces por vídeo.

## 6. Formatos de imagen para mosaicos, revisión por agentes y PDF

- **Decision**: Mantener los fotogramas archivados en `raw/` y `prepared/` como AVIF (codificación rápida por hardware con `av1_nvenc` y bajo espacio en disco). Generar los mosaicos de la primera pasada como WebP (`mosaics/mosaic-NNN.webp`, cuadrícula 4x4 a `1920x1080`, cada miniatura `480x270` con etiqueta `#NNNNNN · MM:SS` de alto contraste). Decodificar a PNG sin pérdida solo los candidatos de la segunda pasada (`candidates/NNNNNN.png`) y las copias relevantes (`relevant/<event_slug>/<source_key>/NNNNNN_<hh>h<mm>m<ss>s.png`).
- **Rationale**:
  - Verificado en la documentación oficial de Typst 0.15 (`image.format`): Typst admite solo `png`, `jpg`, `gif`, `webp`, `svg` y `pdf`. No admite `avif`.
  - Los modelos multimodales usados por Claude Code, Antigravity y OpenCode admiten `png`, `jpeg` y `webp`, no `avif`.
  - Verificado localmente: `Pillow` 13.0.0 y `ffmpeg` 9.0.3 leen los AVIF producidos por `av1_nvenc` sin dependencias extra.
  - Usar WebP en mosaicos reduce el peso y coste de entrada en la primera pasada, mientras PNG sin pérdida en los pocos candidatos (decenas por vídeo) preserva cada píxel de kanji, katakana y texto pequeño para lectura exacta y para la incrustación final en PDF.
- **Alternatives considered**:
  - *Guardar todos los fotogramas preparados como PNG*: dispararía el almacenamiento a decenas de gigabytes por tráiler 4K y perdería la aceleración hardware de `av1_nvenc`.
  - *Pasar AVIF a subagentes o a Typst*: fallaría al abrir las imágenes en la API de visión y al compilar el PDF.

## 7. Orquestación de la skill de revisión con subagentes (FR-019 a FR-025, FR-029)

- **Decision**: Publicar la skill `p6-frame-review` con el mismo contenido en `.agents/skills/p6-frame-review/SKILL.md` y `.claude/skills/p6-frame-review/SKILL.md`, respaldada por subcomandos deterministas de `p6-pipeline` (`review-status`, `build-mosaics`, `record-triage`, `record-notes`, `collect-relevant`, `build-pdf`). Un test en `pytest` verifica que ambas copias de la skill permanecen sincronizadas.
- **Rationale**:
  - El agente coordinador solo lee respuestas JSON compactas de `p6-pipeline` y de los subagentes. Nunca llama a herramientas de lectura sobre imágenes, cumpliendo SC-006.
  - En la primera pasada, cada subagente recibe un lote acotado de 2 a 4 mosaicos (32 a 64 fotogramas) y devuelve listas JSON de IDs `candidates` y `non_candidates`. `record-triage` graba los `non_candidates` en el registro persistente de notas de inmediato (FR-021b) y exporta a PNG solo los candidatos.
  - En la segunda pasada, cada subagente recibe 5 a 8 PNG a resolución completa y devuelve un array JSON validado contra el esquema de FR-022 (incluida lista estructurada de fragmentos de texto con idioma y nivel de legibilidad para manejar varios idiomas o texto dudoso sin inventar).
  - Si el volumen de diapositivas relevantes supera 15 fotogramas, la skill delega a subagentes la revisión de redacción por evento pasando solo notas de texto (FR-029).
  - La skill redacta instrucciones neutras compatibles con los mecanismos de subagentes de Claude Code (`Agent`) y Antigravity (`invoke_subagent`).
- **Alternatives considered**:
  - *Dejar que el agente escriba scripts ad-hoc para montar mosaicos, fusionar JSON y copiar archivos*: gasta tokens repetidos, introduce errores de esquema y complica la reanudación parcial.
  - *Guardar todas las notas de todos los eventos en un único archivo gigante*: genera diffs enormes y dificulta escrituras atómicas por fuente. Usar un JSON por fuente en `analysis/notes/<event_slug>__<source_key>.json` simplifica git y las repeticiones incrementales.

## 8. Generación de la presentación en PDF (FR-026 a FR-028)

- **Decision**: Generar código fuente Typst (`analysis/.build/presentation.typ`, fuera de git) y compilarlo a `analysis/persona-6-analysis.pdf` (dentro de git) con `/usr/bin/typst compile`. Usar papel nativo `presentation-16-9` (`297 x 167.06 mm`) y la pila tipográfica del sistema `("Adwaita Sans", "Noto Sans CJK JP", "DejaVu Sans")` sin paquetes externos de red. Ordenar los eventos por fecha (`YYYY/MM/DD`, desempatando por orden en `sources.yml`), las fuentes por orden en el evento y las diapositivas por marca de tiempo ascendente.
- **Rationale**:
  - `typst` 0.15.1 y `Noto Sans CJK JP` ya están instalados en la máquina. La prueba directa compiló un PDF 16:9 con español, japonés e imagen PNG en una fracción de segundo y sin red.
  - Typst puro evita descargas de `@preview/touying` en entornos offline y ofrece control exacto sobre el layout en dos columnas (imagen a la izquierda sin recorte, metadatos y bloques condicionales a la derecha) para omitir sin huecos vacíos los apartados de texto original y traducción cuando un fotograma no contiene texto (FR-028).
  - El PDF compilado es autocontenido: aunque `relevant/` y `frames/` queden fuera de git, cualquier persona con el repo puede abrir `analysis/persona-6-analysis.pdf` y leer `analysis/notes/*.json`.
- **Alternatives considered**:
  - *Touying (`@preview/touying`)*: exige descargar el paquete del registro en el primer compilado y añade abstracciones innecesarias para diapositivas de plantilla fija.
  - *WeasyPrint o Chromium headless*: Chromium no está instalado en la máquina y WeasyPrint suma dependencias nativas pesadas (Pango/Cairo) innecesarias teniendo `typst`.
  - *ReportLab / FPDF en Python*: peor tipografía CJK y manejo manual de saltos de línea para mezclas de japonés y español.
