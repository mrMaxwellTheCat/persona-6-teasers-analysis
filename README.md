# persona-6-teasers-analysis

Análisis fotograma a fotograma de los teasers de Persona 6 mostrados en The Game Awards 2026.

## Requisitos

- [uv](https://docs.astral.sh/uv/)
- GPU NVIDIA con CUDA 13, `ffmpeg` con NVDEC, NVENC y OpenCL, `yt-dlp` y `gio`

## Uso

```sh
./frames-wizard.py
```

El asistente pide una URL de YouTube o un vídeo local, extrae los fotogramas como AVIF en `<vídeo>_frames_avif/`, mide su parecido en la GPU y te deja elegir cuánto fusionar. Lo descartado va a la papelera.

## Desarrollo

```sh
uv run ruff check .
uv run pytest
```

Las funcionalidades nuevas se especifican con Spec Kit: `/speckit-specify`, `/speckit-plan`, `/speckit-tasks` y `/speckit-implement`.
