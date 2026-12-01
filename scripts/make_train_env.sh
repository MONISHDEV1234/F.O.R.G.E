#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-python3.14}"
TORCH_INDEX_URL="${TORCH_INDEX_URL:-https://download.pytorch.org/whl/cpu}"
VENV_DIR="${VENV_DIR:-$ROOT_DIR/.venv-train}"

if ! command -v "$PYTHON_BIN" >/dev/null 2>&1; then
  echo "Python 3.14 is required. Install it separately (for mise: mise install python@3.14.8), then rerun." >&2
  exit 2
fi
"$PYTHON_BIN" -c 'import sys; assert sys.version_info[:2] == (3,14), f"need Python 3.14, found {sys.version}"'
"$PYTHON_BIN" -m venv "$VENV_DIR"
TRAIN_PY="$VENV_DIR/bin/python"
if [ ! -x "$TRAIN_PY" ]; then TRAIN_PY="$VENV_DIR/Scripts/python.exe"; fi

"$TRAIN_PY" -m pip install --upgrade pip
"$TRAIN_PY" -m pip install --index-url "$TORCH_INDEX_URL" 'torch==2.14.1'
"$TRAIN_PY" -m pip install -r "$ROOT_DIR/requirements-train.txt"
cd "$ROOT_DIR"
"$TRAIN_PY" -m data_tools.check_train_env
