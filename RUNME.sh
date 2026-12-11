#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH="" cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if ! command -v uv >/dev/null 2>&1; then
    echo "Error: falta 'uv' en PATH. Instálalo antes de ejecutar RUNME.sh." >&2
    exit 3
fi

UV_GPU=(nice -n 19 ionice -c3 uv run --python 3.13 --with numpy --with 'cupy-cuda13x[ctk]')

# uv run --with deja los paquetes fuera de site.getsitepackages(): cuda.pathfinder no
# encuentra nvrtc ni las cabeceras de cupy-cuda13x[ctk] si no le das CUDA_PATH.
CUDA_PATH="${CUDA_PATH:-$("${UV_GPU[@]}" python -c 'import nvidia.cu13 as m; print(m.__path__[0])')}"
export CUDA_PATH

exec "${UV_GPU[@]}" p6-pipeline run "$@"
