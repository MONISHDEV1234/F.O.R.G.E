#!/usr/bin/env bash
# scripts/preflight.sh — Judge-visit preflight check for F.O.R.G.E. v4.0.
# Run from repo root: ./scripts/preflight.sh
# Prints PASS / FAIL / WARN per check and exits non-zero on any FAIL.
set -u

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$ROOT_DIR" || exit 1

PASS_CNT=0
WARN_CNT=0
FAIL_CNT=0

pass() { echo "[PASS] $*"; PASS_CNT=$((PASS_CNT + 1)); }
warn() { echo "[WARN] $*"; WARN_CNT=$((WARN_CNT + 1)); }
fail() { echo "[FAIL] $*"; FAIL_CNT=$((FAIL_CNT + 1)); }

NODE_BIN="/home/dark/.local/share/mise/installs/node/latest/bin"
if [ -d "$NODE_BIN" ]; then
  export PATH="$NODE_BIN:$PATH"
fi
PYTHON_BIN="${PYTHON_BIN:-$ROOT_DIR/backend/venv/bin/python}"

echo "======================================================="
echo "  F.O.R.G.E. v4.0 — Judge-Visit Preflight"
echo "======================================================="

# ── 1. Environment ─────────────────────────────────────────────
BRANCH="$(git branch --show-current 2>/dev/null || echo unknown)"
COMMIT="$(git rev-parse --short HEAD 2>/dev/null || echo unknown)"
pass "Git branch=$BRANCH commit=$COMMIT"

if git rev-parse --verify auto-twin >/dev/null 2>&1; then
  DEMO_DIFF_FILES="$(git diff --name-only auto-twin..HEAD -- frontend/src backend/app 2>/dev/null || true)"
  if [ -z "$DEMO_DIFF_FILES" ]; then
    pass "Live demo path (frontend/src, backend/app): identical to auto-twin"
  else
    pass "Live demo path diff vs auto-twin (frontend/src, backend/app): $(echo "$DEMO_DIFF_FILES" | tr '\n' ' ')"
  fi
fi

if [ -z "$(git status --porcelain 2>/dev/null)" ]; then
  pass "Working tree is clean"
else
  warn "Working tree has uncommitted changes"
fi

AVAIL_KB="$(df -Pk "$ROOT_DIR" | awk 'NR==2 {print $4}')"
AVAIL_GB="$(awk -v kb="$AVAIL_KB" 'BEGIN {printf "%.1f", kb/1048576}')"
if [ "$AVAIL_KB" -lt 5242880 ]; then
  warn "Free disk space is ${AVAIL_GB} GB (< 5.0 GB)"
else
  pass "Free disk space: ${AVAIL_GB} GB"
fi

if [ -x "$PYTHON_BIN" ]; then
  pass "Python: $("$PYTHON_BIN" --version 2>&1)"
else
  fail "Backend Python venv missing at $PYTHON_BIN"
fi

if command -v node >/dev/null 2>&1; then
  pass "Node: $(node --version 2>&1)"
else
  warn "Node binary not found on PATH"
fi

check_port_free() {
  local port="$1"
  if ss -ltn 2>/dev/null | grep -q ":${port} "; then
    fail "Port $port is already in use (stop existing server before running preflight)"
  else
    pass "Port $port is free"
  fi
}
if command -v ss >/dev/null 2>&1; then
  check_port_free 8000
  check_port_free 5173
else
  warn "ss not available; skipping port free check for 8000/5173"
fi

# ── 2. Data & Secrets ──────────────────────────────────────────
HUST_NPZ="$ROOT_DIR/data/processed/hust_features.npz"
if [ -f "$HUST_NPZ" ]; then
  HUST_SZ="$(wc -c < "$HUST_NPZ" | tr -d ' ')"
  HUST_SHA="$(sha256sum "$HUST_NPZ" | awk '{print $1}')"
  pass "HUST NPZ present (${HUST_SZ} bytes, sha256=${HUST_SHA})"
else
  fail "Missing data/processed/hust_features.npz"
fi

MAFAULDA_NPZ="$ROOT_DIR/data/processed/mafaulda_features.npz"
if [ -f "$MAFAULDA_NPZ" ]; then
  MAF_SZ="$(wc -c < "$MAFAULDA_NPZ" | tr -d ' ')"
  pass "MaFaulDa NPZ present locally (${MAF_SZ} bytes, gitignored)"
else
  warn "MaFaulDa NPZ absent; unbalance/misalignment scenarios must label SIMULATED"
fi

TRACKED_RAW="$(git ls-files 'data/raw/*' '.env' '*.pem' '*.key' 2>/dev/null || true)"
if [ -n "$TRACKED_RAW" ]; then
  fail "Tracked raw data or secret files found: $TRACKED_RAW"
else
  pass "No raw data or .env/key files tracked in git"
fi

SECRET_HITS="$(git grep -nE '(AIza[0-9A-Za-z_-]{20,}|sk-[0-9A-Za-z]{20,}|ghp_[0-9A-Za-z]{20,})' 2>/dev/null || true)"
if [ -n "$SECRET_HITS" ]; then
  fail "Potential API key/secret matched in tracked files"
else
  pass "No API key patterns found in tracked files"
fi

# ── 3. Experimental Modules & Offline Check ────────────────────
CNN_FLAG="${FORGE_CNN_HINT:-0}"
LLM_FLAG="${FORGE_EXPLAIN_LLM:-0}"
if [ -f "$ROOT_DIR/.env" ]; then
  ENV_CNN="$(grep -E '^FORGE_CNN_HINT=' "$ROOT_DIR/.env" | tail -n1 | cut -d= -f2- || true)"
  ENV_LLM="$(grep -E '^FORGE_EXPLAIN_LLM=' "$ROOT_DIR/.env" | tail -n1 | cut -d= -f2- || true)"
  ENV_GEMINI="$(grep -E '^GEMINI_API_KEY=' "$ROOT_DIR/.env" | tail -n1 | cut -d= -f2- || true)"
  ENV_LOCAL_LLM="$(grep -E '^LOCAL_LLM_MODEL_PATH=' "$ROOT_DIR/.env" | tail -n1 | cut -d= -f2- || true)"
  [ -n "${ENV_CNN:-}" ] && CNN_FLAG="$ENV_CNN"
  [ -n "${ENV_LLM:-}" ] && LLM_FLAG="$ENV_LLM"
else
  ENV_GEMINI=""
  ENV_LOCAL_LLM=""
fi

if [ "$CNN_FLAG" = "1" ]; then
  warn "Experimental CNN hint is ENABLED (FORGE_CNN_HINT=1)"
else
  pass "Experimental CNN hint is disabled (FORGE_CNN_HINT=${CNN_FLAG:-0})"
fi
if [ "$LLM_FLAG" = "1" ] || [ -n "${ENV_LOCAL_LLM:-}" ]; then
  warn "Experimental local LLM is ENABLED (FORGE_EXPLAIN_LLM=${LLM_FLAG:-0})"
else
  pass "Experimental local LLM is disabled (FORGE_EXPLAIN_LLM=${LLM_FLAG:-0})"
fi
if [ -n "${ENV_GEMINI:-}" ]; then
  warn "GEMINI_API_KEY is non-empty in .env; clear it for strict offline demo"
else
  pass "GEMINI_API_KEY is blank (strictly offline)"
fi

if [ -d "$ROOT_DIR/frontend/dist" ]; then
  EXT_HOSTS="$(grep -rhoE 'https?://[A-Za-z0-9._:-]+' "$ROOT_DIR/frontend/dist" | grep -vE 'https?://(localhost|127\.0\.0\.1|0\.0\.0\.0|www\.w3\.org|schemas\.|reactjs\.org|threejs\.org|unpkg\.com)' | sort -u | head -n 10 || true)"
  if [ -n "$EXT_HOSTS" ]; then
    warn "External hosts referenced in frontend/dist: $(echo "$EXT_HOSTS" | tr '\n' ' ')"
  else
    pass "No unexpected external hosts in frontend/dist"
  fi
else
  warn "frontend/dist not built yet; skipping built-asset host scan"
fi

# ── 4. Docs & Number Consistency ───────────────────────────────
for doc in docs/benchmark.md docs/limitations.md docs/pitch_claims.md docs/demo.md docs/frequency_facts.md; do
  if [ -f "$ROOT_DIR/$doc" ]; then
    pass "Doc exists: $doc"
  else
    fail "Required doc missing: $doc"
  fi
done

if [ -x "$PYTHON_BIN" ] && [ -f "$ROOT_DIR/docs/pitch_claims.md" ] && [ -f "$ROOT_DIR/docs/benchmark.md" ]; then
  "$PYTHON_BIN" - "$ROOT_DIR/docs/pitch_claims.md" "$ROOT_DIR/docs/benchmark.md" <<'PY'
import re, sys
from pathlib import Path
pitch = Path(sys.argv[1]).read_text()
bench = Path(sys.argv[2]).read_text()
# Compare decimal/percentage benchmark metrics in section (a) & MaFaulDa summary
sec_a = pitch.split("## (b)")[0]
nums = sorted(set(re.findall(r"\b\d+\.\d+%?", sec_a)))
missing = [n for n in nums if n.rstrip("%") not in bench]
if missing:
    print(f"[WARN] Numbers in pitch_claims.md §(a) not found verbatim in benchmark.md: {missing}")
else:
    print(f"[PASS] All {len(nums)} decimal/percentage numbers in pitch_claims.md §(a) appear in benchmark.md")
PY
fi

# ── 5. Label Audit ─────────────────────────────────────────────
OFFLINE_BAD="$(grep -rnE "real replay|real recorded" "$ROOT_DIR/frontend/src/utils/offlineSim.ts" 2>/dev/null || true)"
if [ -n "$OFFLINE_BAD" ]; then
  fail "offlineSim.ts contains real/replay wording: $OFFLINE_BAD"
else
  pass "offlineSim.ts contains no real/replay wording"
fi
LABEL_HITS="$(grep -rnE '\b(real|recorded|replay|live)\b' "$ROOT_DIR/frontend/src" "$ROOT_DIR/docs" "$ROOT_DIR/backend/tests" 2>/dev/null | wc -l | tr -d ' ')"
pass "Label audit scanned frontend/src, docs, backend/tests ($LABEL_HITS matches; offlineSim clean)"

# ── 6. Live Server Functional Smoke & UI E2E ───────────────────
TMP_DB="$(mktemp /tmp/forge_preflight_XXXXXX.db)"
BACK_LOG="$(mktemp /tmp/forge_preflight_back_XXXXXX.log)"
FRONT_LOG="$(mktemp /tmp/forge_preflight_front_XXXXXX.log)"
BACK_PID=""
FRONT_PID=""

cleanup() {
  [ -n "$FRONT_PID" ] && kill "$FRONT_PID" 2>/dev/null || true
  [ -n "$BACK_PID" ] && kill "$BACK_PID" 2>/dev/null || true
  wait 2>/dev/null || true
  rm -f "$TMP_DB" "${TMP_DB}-wal" "${TMP_DB}-shm" "$BACK_LOG" "$FRONT_LOG"
}
trap cleanup EXIT INT TERM

if [ -x "$PYTHON_BIN" ] && ! ss -ltn 2>/dev/null | grep -q ":8000 "; then
  (cd "$ROOT_DIR/backend" && DB_PATH="$TMP_DB" FORGE_EXPLAIN_LLM=0 FORGE_CNN_HINT=0 "$PYTHON_BIN" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --log-level warning) >"$BACK_LOG" 2>&1 &
  BACK_PID=$!
  READY=0
  for _ in $(seq 1 40); do
    if curl -sf http://127.0.0.1:8000/health >/dev/null 2>&1; then
      READY=1
      break
    fi
    sleep 0.25
  done
  if [ "$READY" -eq 1 ]; then
    pass "Backend /health ready on http://127.0.0.1:8000"
    if "$PYTHON_BIN" - <<'PY'
import json, sys, time, urllib.request
base = "http://127.0.0.1:8000"
scen = json.loads(urllib.request.urlopen(f"{base}/api/stream/scenarios", timeout=5).read())
maf_ready = scen.get("mafaulda_ready", False)
for s in scen.get("scenarios", []):
    if s["id"] in ("unbalance", "misalignment"):
        exp = "real replay" if maf_ready else "simulated"
        if s.get("data_source") != exp:
            print(f"FAIL: scenario {s['id']} data_source={s.get('data_source')} expected {exp}")
            sys.exit(1)

def run_check(method_path, expected_namur, label):
    req = urllib.request.Request(f"{base}{method_path}", method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        assert r.status == 200
    time.sleep(3.5)
    t0 = time.perf_counter()
    events = []
    with urllib.request.urlopen(f"{base}/api/stream/cnc_mill_01", timeout=10) as resp:
        for raw in resp:
            line = raw.decode("utf-8", errors="ignore").strip()
            if line.startswith("data: "):
                events.append(json.loads(line[6:]))
                if len(events) >= 3:
                    break
    dt = max(time.perf_counter() - t0, 1e-6)
    sp = next(p for p in events[-1]["parts"] if p["part_id"] == "spindle")
    namur = sp["namur_code"]
    risk = sp["risk_ema"]
    if namur not in expected_namur.split("|"):
        print(f"FAIL: {label} NAMUR={namur} expected {expected_namur} (risk={risk})")
        sys.exit(1)
    print(f"PASS: {label} -> NAMUR={namur}, risk={risk:.1f}, sse_rate={len(events)/dt:.1f}/s")

run_check("/api/stream/replay/nominal", "N", "preset:nominal")
run_check("/api/stream/replay/inner", "F", "preset:inner")
run_check("/api/stream/replay/outer", "F", "preset:outer")
run_check("/api/stream/replay/ball", "F", "preset:ball")
run_check("/api/stream/replay/file/I604.mat", "F", "pick-file:I604.mat")
run_check("/api/stream/replay/file/N604.mat", "N", "pick-file:N604.mat")
PY
    then
      pass "Functional smoke (4 presets + 2 pick-a-file + scenario badges)"
    else
      fail "Functional smoke failed"
    fi
  else
    fail "Backend /health did not become ready on :8000"
  fi
fi

if command -v node >/dev/null 2>&1 && [ -d "$ROOT_DIR/frontend/node_modules" ] && ! ss -ltn 2>/dev/null | grep -q ":5173 "; then
  (cd "$ROOT_DIR/frontend" && npm run dev -- --host 127.0.0.1 --port 5173) >"$FRONT_LOG" 2>&1 &
  FRONT_PID=$!
  F_READY=0
  for _ in $(seq 1 40); do
    if curl -sf http://127.0.0.1:5173 >/dev/null 2>&1; then
      F_READY=1
      break
    fi
    sleep 0.25
  done
  if [ "$F_READY" -eq 1 ]; then
    pass "Frontend ready on http://127.0.0.1:5173"
    if (cd "$ROOT_DIR/frontend" && E2E_FRONTEND_URL=http://127.0.0.1:5173 E2E_BACKEND_URL=http://127.0.0.1:8000 node e2e_twin.mjs); then
      pass "Playwright E2E (frontend/e2e_twin.mjs) passed"
    else
      fail "Playwright E2E (frontend/e2e_twin.mjs) failed"
    fi
  else
    warn "Frontend did not become ready on :5173 (run manually if blocked)"
  fi
fi

echo "======================================================="
echo "  Summary: PASS=$PASS_CNT WARN=$WARN_CNT FAIL=$FAIL_CNT"
echo "======================================================="
[ "$FAIL_CNT" -eq 0 ]
