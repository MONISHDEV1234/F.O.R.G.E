#!/usr/bin/env bash
# run.sh — F.O.R.G.E. v4.0 launcher (Linux/macOS)
# Starts backend (FastAPI/Uvicorn on :8000) and frontend (Vite on :5173).
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NODE_BIN="/home/dark/.local/share/mise/installs/node/latest/bin"
export PATH="$NODE_BIN:$PATH"
VENV="$SCRIPT_DIR/backend/venv"

echo "======================================================="
echo "  F.O.R.G.E. v4.0 — Launching"
echo "======================================================="

# ── Pre-flight checks ─────────────────────────────────────────
if [ ! -d "$VENV" ]; then
  echo "ERROR: Backend venv not found. Run ./setup.sh first."
  exit 1
fi
if [ ! -d "$SCRIPT_DIR/frontend/node_modules" ]; then
  echo "ERROR: Frontend node_modules missing. Run ./setup.sh first."
  exit 1
fi

cleanup() {
  echo ""
  echo "Stopping F.O.R.G.E. servers..."
  kill $(jobs -p) 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# ── Backend ───────────────────────────────────────────────────
echo "[1/2] Starting backend  → http://localhost:8000"
(
  cd "$SCRIPT_DIR/backend"
  "$VENV/bin/python" -m uvicorn app.main:app \
    --host 0.0.0.0 \
    --port 8000 \
    --reload \
    --log-level info
) &

# ── Frontend ──────────────────────────────────────────────────
echo "[2/2] Starting frontend → http://localhost:5173"
(
  cd "$SCRIPT_DIR/frontend"
  npm run dev
) &

echo ""
echo "======================================================="
echo "  Backend:  http://localhost:8000"
echo "  Frontend: http://localhost:5173"
echo "  API docs: http://localhost:8000/docs"
echo "  Press Ctrl+C to stop both."
echo "======================================================="
wait
