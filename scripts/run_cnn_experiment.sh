#!/usr/bin/env bash
set -euo pipefail
ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
if [[ "${1:-}" == "--smoke" ]]; then
  python -m data_tools.train_cnn --smoke --out-dir results/cnn/smoke
  python -m data_tools.eval_cnn --smoke --predictions results/cnn/smoke/heldout_predictions.npz --iterations 20 --out results/cnn/smoke/evaluation.json
  exit 0
fi
python -m data_tools.audit_hust_raw --raw-dir data/raw/hust
python -m data_tools.train_cnn --raw-dir data/raw/hust --out-dir results/cnn
python -m data_tools.eval_cnn --predictions results/cnn/heldout_predictions.npz --iterations 1000 --out results/cnn/evaluation.json
