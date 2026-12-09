#!/usr/bin/env bash
# run.sh — F.O.R.G.E. v4.0 launcher (Linux/macOS)
# Starts the backend (FastAPI/Uvicorn) and the frontend (Vite dev server).
#
# Environment overrides:
#   FORGE_BACKEND_PORT   backend port            (default 8000)
#   FORGE_FRONTEND_PORT  frontend port           (default 5173)
#   FORGE_RELOAD=1       restart backend on code changes (dev only; also resets the learned baseline)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
VENV="$SCRIPT_DIR/backend/venv"
BACKEND_HOST="127.0.0.1"
BACKEND_PORT="${FORGE_BACKEND_PORT:-8000}"
FRONTEND_PORT="${FORGE_FRONTEND_PORT:-5173}"
BACKEND_URL="http://$BACKEND_HOST:$BACKEND_PORT"

echo "======================================================="
echo "  F.O.R.G.E. v4.0 — Launching"
echo "======================================================="

# ── Pre-flight checks ─────────────────────────────────────────
if [ ! -x "$VENV/bin/python" ]; then
  echo "ERROR: Backend venv not found. Run ./setup.sh first."
  exit 1
fi
if [ ! -d "$SCRIPT_DIR/frontend/node_modules" ]; then
  echo "ERROR: Frontend node_modules missing. Run ./setup.sh first."
  exit 1
fi
command -v npm >/dev/null 2>&1 || { echo "ERROR: npm not found on PATH"; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "ERROR: curl not found on PATH"; exit 1; }

port_in_use() {
  "$VENV/bin/python" - "$1" <<'PY'
import socket, sys
s = socket.socket()
try:
    s.bind(("127.0.0.1", int(sys.argv[1])))
except OSError:
    sys.exit(0)  # in use
finally:
    s.close()
sys.exit(1)
PY
}
for spec in "backend:$BACKEND_PORT:FORGE_BACKEND_PORT" "frontend:$FRONTEND_PORT:FORGE_FRONTEND_PORT"; do
  IFS=: read -r name port var <<<"$spec"
  if port_in_use "$port"; then
    echo "ERROR: port $port ($name) is already in use. Stop that process or set $var to a free port."
    exit 1
  fi
done

cleanup() {
  echo ""
  echo "Stopping F.O.R.G.E. servers..."
  kill $(jobs -p) 2>/dev/null || true
  wait 2>/dev/null || true
}
trap cleanup EXIT INT TERM

# ── Backend ───────────────────────────────────────────────────
echo "[1/2] Starting backend  → $BACKEND_URL"
RELOAD_FLAG=()
if [ "${FORGE_RELOAD:-0}" = "1" ]; then RELOAD_FLAG=(--reload); fi
(
  cd "$SCRIPT_DIR/backend"
  "$VENV/bin/python" -m uvicorn app.main:app \
    --host "$BACKEND_HOST" \
    --port "$BACKEND_PORT" \
    "${RELOAD_FLAG[@]}" \
    --log-level info
) &

# Wait for /health (first start loads numpy/scikit-learn and can take a while on slow disks)
READY=0
for _ in $(seq 1 120); do
  if curl -sf "$BACKEND_URL/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 0.5
done
if [ "$READY" -ne 1 ]; then
  echo "ERROR: Backend did not become healthy on $BACKEND_URL/health within 60 s"
  exit 1
fi

# ── Frontend ──────────────────────────────────────────────────
echo "[2/2] Starting frontend → http://localhost:$FRONTEND_PORT"
(
  cd "$SCRIPT_DIR/frontend"
  FORGE_BACKEND_URL="$BACKEND_URL" npm run dev -- --host 127.0.0.1 --port "$FRONTEND_PORT" --strictPort
) &

echo ""
echo "======================================================="
echo "  READY:"
echo "  Frontend: http://localhost:$FRONTEND_PORT  (or http://127.0.0.1:$FRONTEND_PORT)"
echo "  Backend:  $BACKEND_URL  (health: /health, /api/health)"
echo "  API docs: $BACKEND_URL/docs"
echo "  Press Ctrl+C to stop both."
echo "======================================================="
wait
