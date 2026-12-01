#!/usr/bin/env bash
# scripts/demo_reset.sh — Stop F.O.R.G.E. servers, safely clear demo SQLite DB, and restart clean.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
DEMO_DB="${FORGE_DEMO_DB:-$ROOT_DIR/backend/data/forge.db}"

echo "Stopping any running F.O.R.G.E. backend/frontend servers..."
pkill -f "uvicorn app.main:app" 2>/dev/null || true
pkill -f "vite.*5173" 2>/dev/null || true
sleep 1

echo "Demo SQLite DB path: $DEMO_DB"
if [ -f "$DEMO_DB" ] || [ -f "${DEMO_DB}-wal" ] || [ -f "${DEMO_DB}-shm" ]; then
  read -r -p "Delete demo SQLite files ($DEMO_DB*)? [y/N] " REPLY
  case "$REPLY" in
    [yY][eE][sS]|[yY])
      rm -f "$DEMO_DB" "${DEMO_DB}-wal" "${DEMO_DB}-shm"
      echo "Cleared demo SQLite DB."
      ;;
    *)
      echo "Aborted DB deletion; existing DB kept."
      exit 1
      ;;
  esac
else
  echo "No existing demo DB found at $DEMO_DB."
fi

echo "Restarting F.O.R.G.E. via ./run.sh..."
exec "$ROOT_DIR/run.sh"
