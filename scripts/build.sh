#!/usr/bin/env bash
set -euo pipefail

if [[ -z "${CONDA_PREFIX:-}" ]]; then
    echo "Activate the project conda environment first: conda activate win-fan-control" >&2
    exit 1
fi

export UV_PROJECT_ENVIRONMENT="${CONDA_PREFIX}"
uv sync --group build
python scripts/make_icon.py
if [[ -d "${CONDA_PREFIX}/Library/bin" ]]; then
    export PATH="${CONDA_PREFIX}/Library/bin:${PATH}"
fi
pyinstaller --noconfirm --clean ThinkBookFanControl.spec
