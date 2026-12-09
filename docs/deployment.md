# F.O.R.G.E. v4.0 — Deployment, Operations & Troubleshooting Guide

> **Scope:** Software-only single-host deployment guide (Linux/macOS). Multi-host clustering and physical industrial sensor/PLC integration have not been tested.

---

## 1. Installation

1. **Prerequisites:** Python `3.11+`, Node.js `18+` / `npm`, SQLite 3.
2. **Automated Setup:**
   ```bash
   ./setup.sh
   ```
   This copies `.env.example` to `.env` (if absent), creates `backend/venv`, installs `backend/requirements.txt`, installs `frontend/` Node packages, and creates `data/raw/` and `data/processed/`.

---

## 2. Configuration (`.env`)

Copy `.env.example` to `.env` and replace all placeholder values before use:

| Variable | Description | Example / Placeholder |
|---|---|---|
| `SECRET_KEY` | JWT signing key (`>=32` random chars) | `CHANGE-ME-IN-DOT-ENV` |
| `FORGE_DEV_DEMO_MODE` | Seed dev demo users (`0` disabled by default, `1` dev only) | `0` |
| `FORGE_REQUIRE_AUTH` | Require login for every API except `/health`, `/api/auth/login`, `/api/auth/config` and device ingest (`1` on any shared network) | `0` |
| `FORGE_CORS_ORIGINS` | Comma-separated allowed CORS origins | `http://localhost:5173,http://127.0.0.1:5173` |
| `DB_PATH` | SQLite WAL database path | `./data/forge.db` |
| `DEVICE_KEYS` | Comma-separated `key:label` pairs for `/api/ingest` | `devkey-sim-001:simulator,devkey-edge-001:edge_node_1` |
| `HOST` / `PORT` | Backend bind address | `127.0.0.1` / `8000` |
| `BASELINE_WARMUP_SAMPLES` | Healthy packets collected per machine before scoring (600 = 60 s at 10 Hz) | `600` |
| `FORGE_SIMULATOR` | Run the built-in CNC simulator (`0` when only real edge nodes send data) | `1` |
| `RISK_EMA_ALPHA` | EMA smoothing factor `(0, 1)` for the risk index | `0.25` |
| `FORGE_LOG_LEVEL` | Backend log level (`DEBUG`, `INFO`, `WARNING`) | `INFO` |
| `FORGE_AUTO_LEARN_OPERATING_POINTS` | Learn a new speed/load automatically after a warmup's worth of data there (`0` = an engineer confirms it) | `0` |
| `FORGE_MQTT_URL` | Subscribe to an MQTT broker (`mqtt://user:pass@host:1883`, `mqtts://…`). Device keys do not apply; secure the broker | unset |
| `FORGE_MQTT_TOPIC` | Subscription; the first `+` level is the machine id | `forge/+/telemetry` |
| `FORGE_MQTT_QOS` | Subscription QoS (0–2) | `1` |
| `FORGE_MQTT_CA_FILE` | CA bundle for `mqtts://` with a private CA | system CAs |
| `FORGE_ALERT_WEBHOOK_URL` | POST a JSON notification when an alert opens or escalates to F (includes a Slack-compatible `text`) | unset |
| `FORGE_ALERT_WEBHOOK_SECRET` | HMAC-SHA256 key for the `X-Forge-Signature` header | unset |
| `FORGE_ALERT_WEBHOOK_MIN_STATE` | `O` notifies on Out of Spec and Failure; `F` only on Failure | `O` |
| `FORGE_PERSIST_MODELS` | Save learned baselines and restore them after a restart (`0` re-learns every start) | `1` |
| `FORGE_MODEL_DIR` | Where baselines are saved (relative to `backend/`). Files are pickles: keep it writable only by the server | `./data/models` |
| `RETENTION_RAW_HOURS` | Hours to retain raw 10 Hz rows before pruning | `24` |
| `RETENTION_1S_DAYS` | Days to keep 1-second telemetry summaries (`telemetry_1s`) | `7` |
| `RISK_HISTORY_DAYS` | Days to keep per-part risk history for trend charts | `7` |
| `RISK_HISTORY_INTERVAL_S` | Seconds between stored risk samples per part | `5` |
| `FORGE_EXPLAIN_LLM` | Enable optional LLM explanation polishing (`0` or `1`) | `0` |
| `FORGE_EXPLAIN_PROVIDER` | Local LLM provider (`llama.cpp` or `ollama`) | `llama.cpp` |
| `FORGE_EXPLAIN_ENDPOINT` | Local LLM OpenAI-compatible chat endpoint | `http://127.0.0.1:8080/v1/chat/completions` |

## Authentication & users

With `FORGE_REQUIRE_AUTH=1` the web UI shows a sign-in screen and every API call needs a Bearer JWT
(the live SSE stream takes it as `?access_token=`, because browsers cannot add headers to `EventSource`).
`SECRET_KEY` must then be at least 32 random bytes, or the backend refuses to start.

| Role | Can do |
|---|---|
| `operator` | View fleet, 3D twin, history and alerts |
| `engineer` | Everything an operator can, plus run scenarios/replays and simulator overrides (`/api/admin/*`) |
| `admin` | Everything, plus user management (`/api/auth/users`) |

Create the first admin from the server (no demo users exist unless `FORGE_DEV_DEMO_MODE=1`):

```bash
cd backend
venv/bin/python -m app.manage create-user admin --role admin   # prompts for the password
venv/bin/python -m app.manage list-users
venv/bin/python -m app.manage set-password admin
```

Passwords are stored as PBKDF2-HMAC-SHA256 (600,000 iterations). Older SHA-256 hashes still work and
are upgraded automatically the next time that user signs in.

Never commit `.env` or real `SECRET_KEY` / `GEMINI_API_KEY` / `DEVICE_KEYS` values to version control.

---

## 3. Startup & Shutdown

- **Start full stack (Backend + Frontend):**
  ```bash
  ./run.sh
  ```
- **Start backend only:**
  ```bash
  cd backend && venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
  ```
- **Graceful Shutdown:** Send `SIGINT` (`Ctrl+C`) or `SIGTERM`. FastAPI's `lifespan` stops `SimulatorConnector` and `retention_service` daemon threads cleanly.
- **Health Check:** `GET /health` or `GET /api/health` returns `status` (`"ok"` or `"degraded"` if `db_ok=false`), `db_ok`, `llm_endpoint_configured`, `local_llm_reachable`, and `local_llm_status`.

---

## 4. Local LLM Setup (`llama.cpp`, Optional)

Detection **never** depends on an LLM; when disabled or unreachable, FORGE falls back to deterministic template explanations.

1. Start `llama-server` with a `.gguf` model (e.g., `Qwen2.5-3B-Instruct Q4_K_M`) on `127.0.0.1:8080`.
2. Set in `.env`:
   ```env
   FORGE_EXPLAIN_LLM=1
   FORGE_EXPLAIN_PROVIDER=llama.cpp
   FORGE_EXPLAIN_ENDPOINT=http://127.0.0.1:8080/v1/chat/completions
   FORGE_EXPLAIN_TIMEOUT=2.0
   ```
3. Verify `/health` reports `"local_llm_reachable": true` and `"local_llm_status": "reachable"`.

---

## 5. SQLite WAL Database Backup & Recovery

FORGE uses SQLite in WAL mode (`PRAGMA journal_mode=WAL`).

- **Online Hot Backup (safe while running):**
  ```bash
  sqlite3 data/forge.db ".backup 'data/forge_backup_$(date +%Y%m%d_%H%M%S).db'"
  ```
- **Offline Restore:**
  1. Stop the backend (`Ctrl+C` / `SIGTERM`).
  2. Replace `data/forge.db` (and remove stale `-wal`/`-shm` files if restoring an older snapshot).
  3. Restart the backend; `reset_baselines_after_restart()` automatically resets stale `active` states to `collecting` so in-memory `PartIsolationForest` detectors are never out of sync with disk.

---

## 6. Troubleshooting

| Symptom | Likely Cause | Resolution |
|---|---|---|
| `401`/`403` on `/api/ingest` | Missing or invalid `X-Device-Key` | Check `DEVICE_KEYS` in `.env` and restart backend |
| `422` on `/api/ingest` | Non-finite (`NaN`/`Inf`) or hard out-of-order timestamp | Inspect sensor payload; hard OOO (`>30s` behind) is intentionally rejected |
| `/health` shows `status="degraded"`, `db_ok=false` | Unwritable `DB_PATH` or corrupt SQLite file | Check directory permissions and disk space for `DB_PATH` |
| `/health` shows `local_llm_status="unreachable"` | `llama-server` not running on `FORGE_EXPLAIN_ENDPOINT` | Start `llama-server` or set `FORGE_EXPLAIN_LLM=0` |

---

## 7. Performance Benchmark Summary

Measured software-only throughput on this host (Phase 5/6 Virtual Sensor Lab, per-machine locking + vectorized `tree.apply()` scoring):
- **3–5 concurrent virtual machines:** sustained `29.40–29.49 pps` at `30 Hz` aggregate target (`0` errors).
- **Single machine stream:** `~10.55 pps` under `realtime=True` alongside `SimulatorConnector`.
