#!/usr/bin/env bash
# setup.sh — F.O.R.G.E. v4.0 setup script (Linux/macOS)
# Run once after cloning. Re-running is safe (idempotent).
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

echo "======================================================="
echo "  F.O.R.G.E. v4.0 — Environment Setup"
echo "======================================================="

# ── 0. Check required tools ───────────────────────────────────
echo ""
echo "[0/4] Checking tools..."
command -v python3 >/dev/null 2>&1 || { echo "ERROR: python3 not found"; exit 1; }
command -v node >/dev/null 2>&1 || { echo "ERROR: node not found (install Node.js 20+, e.g. via your package manager, nvm or mise)"; exit 1; }
node -e 'process.exit(parseInt(process.versions.node) >= 20 ? 0 : 1)' \
  || { echo "ERROR: Node.js 20+ required, got $(node --version)"; exit 1; }
node -e 'const [a,b]=process.versions.node.split(".").map(Number); process.exit(a > 22 || (a === 22 && b >= 15) ? 0 : 1)' \
  || echo "  NOTE: Node $(node --version) runs the app, but the frontend unit tests (npm test) need Node 22.15+."
command -v npm >/dev/null 2>&1 || { echo "ERROR: npm not found"; exit 1; }
python3 -c "import sys; v=sys.version_info; assert v>=(3,11), f'Python 3.11+ required, got {v.major}.{v.minor}'" \
  || { echo "ERROR: Python 3.11+ required"; exit 1; }
echo "  Python $(python3 --version), Node $(node --version), npm $(npm --version)"

# ── 1. Copy .env if missing ───────────────────────────────────
echo ""
echo "[1/4] Environment file..."
if [ ! -f "$SCRIPT_DIR/.env" ]; then
  cp "$SCRIPT_DIR/.env.example" "$SCRIPT_DIR/.env"
  echo "  Created .env from .env.example — edit it before production use."
else
  echo "  .env already exists, skipping."
fi

# ── 2. Backend virtualenv + deps ─────────────────────────────
echo ""
echo "[2/4] Backend Python virtualenv..."
VENV="$SCRIPT_DIR/backend/venv"
if [ ! -d "$VENV" ]; then
  python3 -m venv "$VENV"
fi
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -r "$SCRIPT_DIR/backend/requirements.txt"
echo "  Backend deps installed."

# ── 3. Frontend npm deps ──────────────────────────────────────
echo ""
echo "[3/4] Frontend npm install..."
cd "$SCRIPT_DIR/frontend"
if [ -f package-lock.json ]; then npm ci; else npm install; fi
cd "$SCRIPT_DIR"
echo "  Frontend deps installed."

# ── 4. Data directory ─────────────────────────────────────────
echo ""
echo "[4/4] Data directories..."
mkdir -p "$SCRIPT_DIR/data/processed" "$SCRIPT_DIR/data/raw"
echo "  data/processed and data/raw created."

echo ""
echo "======================================================="
echo "  Setup complete! Start the app with: ./run.sh"
echo "======================================================="
