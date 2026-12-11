#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(CDPATH="" cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

if ! command -v uv >/dev/null 2>&1; then
    echo "Error: falta 'uv' en PATH. Instálalo antes de ejecutar RUNME.sh." >&2
    exit 3
fi

exec nice -n 19 ionice -c3 uv run --python 3.13 --with numpy --with 'cupy-cuda13x[ctk]' p6-pipeline run "$@"
