# persona-6-teasers-analysis

Análisis fotograma a fotograma de los teasers de Persona 6.

## Requisitos

- [uv](https://docs.astral.sh/uv/)
- GPU NVIDIA con CUDA 13, `ffmpeg` con NVDEC, NVENC (`av1_nvenc`) y OpenCL (`tonemap_opencl`, `nlmeans_opencl`, `unsharp_opencl`), `ffprobe`, `yt-dlp`, `gio` y `typst`

## Uso principal

1. Edita `sources.yml` con los eventos y vídeos (URL suelta u objeto con `link`, `start` y `end`).
2. Ejecuta el pipeline de preparación en GPU y prioridad mínima (`nice 19`, `ionice -c3`):

```sh
./RUNME.sh
```

`RUNME.sh` valida `sources.yml`, descarga vídeos o tramos reutilizando lo ya descargado, descarta subidas duplicadas dentro de cada evento quedándose con la de mayor detalle, extrae los fotogramas en AVIF, elimina repetidos y fotogramas vacíos o de fundido enviando todo descarte a la papelera (`gio trash`), aplica mejora ligera sin IA en OpenCL y construye mosaicos WebP. No gasta tokens de IA.

3. Cuando `./RUNME.sh` indique qué fuentes están listas, pide a tu agente de código que ejecute la skill `p6-frame-review`. La skill revisa en dos pasadas mediante subagentes, guarda las notas en `analysis/notes/`, copia los relevantes (`>= 4/5`) a `relevant/` y compila `analysis/persona-6-analysis.pdf`.

## Asistente interactivo legado

`./frames-wizard.py` sigue disponible para procesar un vídeo individual paso a paso.

## Desarrollo

```sh
uv run ruff check .
uv run pytest
uv run p6-pipeline validate --sources sources.yml --json
```
