#!/usr/bin/env bash
# scripts/smoke_demo.sh — End-to-end demo smoke test for F.O.R.G.E. v4.0.
# Starts the backend against a temporary SQLite DB, waits for /health,
# runs all 4 HUST 6206 replay presets (nominal, inner, outer, ball),
# verifies SSE stream events + NAMUR states, prints PASS/FAIL, and exits non-zero on failure.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/backend/venv/bin/python}"
PORT="${SMOKE_PORT:-8011}"
BASE_URL="http://127.0.0.1:${PORT}"

# Accept a path or a command name on PATH (CI passes PYTHON_BIN=python).
if ! PYTHON_BIN="$(command -v "$PYTHON_BIN")"; then
  echo "FAIL: Python interpreter not found (set PYTHON_BIN or run ./setup.sh)"
  exit 1
fi

TMP_DB="$(mktemp /tmp/forge_smoke_XXXXXX.db)"
SERVER_LOG="$(mktemp /tmp/forge_smoke_XXXXXX.log)"
SERVER_PID=""

cleanup() {
  if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
    kill "$SERVER_PID" 2>/dev/null || true
    wait "$SERVER_PID" 2>/dev/null || true
  fi
  rm -f "$TMP_DB" "${TMP_DB}-wal" "${TMP_DB}-shm" "$SERVER_LOG"
}
trap cleanup EXIT INT TERM

echo "Starting backend on $BASE_URL (temp DB: $TMP_DB)..."
(
  cd "$ROOT_DIR/backend"
  FORGE_REQUIRE_AUTH=0 DB_PATH="$TMP_DB" "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT" --log-level warning
) >"$SERVER_LOG" 2>&1 &
SERVER_PID=$!

# 1. Wait for /health
READY=0
for _ in $(seq 1 120); do
  if curl -sf "$BASE_URL/health" >/dev/null 2>&1; then
    READY=1
    break
  fi
  sleep 0.5
done

if [ "$READY" -ne 1 ]; then
  echo "FAIL: /health did not become ready"
  cat "$SERVER_LOG"
  exit 1
fi
echo "PASS: /health ready"

# 2. Trigger each preset, verify HTTP 200, and check SSE stream NAMUR state + >=2 events
FAILURES=0

check_preset() {
  local preset="$1"
  local expected_namur="$2"

  local code
  code="$(curl -s -o /dev/null -w "%{http_code}" -X POST "$BASE_URL/api/stream/replay/$preset")"
  if [ "$code" != "200" ]; then
    echo "FAIL: POST /api/stream/replay/$preset returned HTTP $code"
    FAILURES=$((FAILURES + 1))
    return
  fi
  echo "PASS: POST /api/stream/replay/$preset -> HTTP 200"

  # Wait briefly for replay stream to progress, then read >=2 SSE frames and check spindle NAMUR
  sleep 4
  if ! "$PYTHON_BIN" - "$BASE_URL" "$expected_namur" "$preset" <<'PY'
import json, sys, urllib.request

base_url, expected, preset = sys.argv[1], sys.argv[2], sys.argv[3]
req = urllib.request.Request(f"{base_url}/api/stream/cnc_mill_01")
events = []
with urllib.request.urlopen(req, timeout=10) as resp:
    for raw in resp:
        line = raw.decode("utf-8", errors="ignore").strip()
        if line.startswith("data: "):
            events.append(json.loads(line[6:]))
            if len(events) >= 2:
                break

if len(events) < 2:
    print(f"FAIL: {preset} SSE emitted {len(events)} events (<2)")
    sys.exit(1)

last = events[-1]
spindle = next((p for p in last.get("parts", []) if p.get("part_id") == "spindle"), None)
if spindle is None:
    print(f"FAIL: {preset} spindle part missing in SSE payload")
    sys.exit(1)

namur = spindle.get("namur_code")
risk = spindle.get("risk_ema")
allowed = expected.split("|")
if namur not in allowed:
    print(f"FAIL: {preset} SSE spindle NAMUR={namur} (expected {allowed}), risk={risk}")
    sys.exit(1)

print(f"PASS: {preset} SSE >=2 events, spindle NAMUR={namur}, risk={risk}")
PY
  then
    FAILURES=$((FAILURES + 1))
  fi
}

check_preset "nominal" "N"
check_preset "inner" "F"
check_preset "outer" "F"
check_preset "ball" "F"

if [ "$FAILURES" -ne 0 ]; then
  echo "SMOKE TEST FAILED ($FAILURES check(s) failed)"
  exit 1
fi

echo "ALL SMOKE CHECKS PASSED"
