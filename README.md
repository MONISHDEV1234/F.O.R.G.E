# F.O.R.G.E. v4.0 — Quickstart & Architecture

Offline-first industrial machine-health platform: per-part unsupervised anomaly detection (`IsolationForest`), Z-score feature attribution, NAMUR NE 107 status mapping, interactive 3D CNC Digital Twin (`Three.js` / React), and optional local LLM (`llama.cpp` / Qwen2.5) explanation polishing.

## Prerequisites & Setup (Linux)

- Python `3.11+`, Node.js `20+` / `npm` (`22.15+` to run the frontend unit tests), SQLite 3.

```bash
./setup.sh
```

This creates `.env` from `.env.example`, sets up `backend/venv`, installs Python and Node dependencies, and creates `data/raw/` and `data/processed/`.

## Run

```bash
./run.sh
```

- **Frontend 3D Twin UI:** `http://127.0.0.1:5173` (or `http://localhost:5173`)
- **Backend API:** `http://127.0.0.1:8000` (`/docs`, `/health`, `/api/ingest`, `/api/machines`, `/api/alerts`)

Ports are configurable: `FORGE_BACKEND_PORT=8010 FORGE_FRONTEND_PORT=5180 ./run.sh`. The script stops with a clear
message if a port is already taken. `FORGE_RELOAD=1` restarts the backend on code changes (this also resets the learned baseline).

### Sign-in (optional)

Authentication is off by default for local demos. On a shared network set `FORGE_REQUIRE_AUTH=1` and a
32+ byte `SECRET_KEY` in `.env`, then create a user with `cd backend && venv/bin/python -m app.manage create-user admin --role admin`.
Roles are `operator` (view), `engineer` (also run scenarios) and `admin` (also manage users); see
[docs/deployment.md](docs/deployment.md#authentication--users).

## Docker

```bash
docker compose up --build        # UI and API on http://127.0.0.1:8000
docker compose exec forge python -m app.manage create-user admin --role admin
```

Data and learned baselines persist in the `forge-data` volume. The port is bound to localhost; before exposing
it, set `FORGE_REQUIRE_AUTH=1`, a 32+ byte `SECRET_KEY` and your own `DEVICE_KEYS`.

## Architecture & ML Pipeline

1. **Ingestion (`POST /api/ingest`):** Authenticates `X-Device-Key`, validates finite timestamps and `1..64` finite channels against `CHANNEL_RANGES`, checks duplicate/out-of-order/flat-line packets, and persists raw telemetry to SQLite WAL (`telemetry`) with incremental 1-second downsampling (`telemetry_1s`).
2. **Feature Extraction:** Per-`(machine_id, part_id)` `5.0 s` rolling windows compute `7` deterministic statistics per sensor (`mean, std, min, max, rms, roc, crest`; `126` features across `6` `cnc_mill` parts).
3. **Anomaly Detection:** `MachineBaselineEngine` trains per-part `PartIsolationForest` (`n_estimators=150, contamination=0.02`) on healthy warmup windows (`BASELINE_WARMUP_SAMPLES=600`, 60 s at 10 Hz), smooths risk with `EMA_ALPHA=0.25`, and maps to NAMUR NE 107 (`N < 35 <= M < 55 <= O < 80 <= F`, `C` while collecting).
4. **Non-Blocking Explanations (`local_llm -> gemini -> template`):** Returns deterministic template explanations immediately while optionally polishing explanations asynchronously via `llama.cpp` (`FORGE_EXPLAIN_LLM=1`), gated by `app/explain/validator.py` so ungrounded or invalid LLM outputs never reach the UI.

## Digital twins

On the Fleet page, **+ New digital twin** lets an engineer pick a machine model: the *Compact CNC Mill* or the
*5-Axis Machining Center*. The machine is registered with that model, the built-in simulator starts feeding it, and
its 3D model, part names, alerts and scenarios (Scenario control on the twin page) all run on it. Twins survive a
restart; deleting one stops its simulation. API: `GET /api/machines/twin-types`, `POST /api/machines/twin`.
New models are a `config/machines/<type>.json` plus an entry in `TWIN_TYPES` (`backend/app/api/machines.py`).
Limitation: replay-based scenarios (HUST/MaFaulDa) run one at a time across the whole fleet.

## Alerts & Maintenance

- **Alert episodes:** repeated O/F alarms on the same part are grouped into one episode (first seen, last seen,
  number of alarms, peak risk, worst state) until the part has been quiet for 5 minutes or the episode is resolved.
- **Lifecycle:** *Alerts* page → Acknowledge → Resolve (with an optional note). `GET /api/alerts?status=open,acknowledged`,
  `POST /api/alerts/{id}/ack`, `POST /api/alerts/{id}/resolve`, `GET /api/alerts/summary` (nav badge counts).
- **Work orders:** *Create work order* on an alert pre-fills the part's recommended action from
  `config/machines/<type>.json`. Flow: pending → approved (engineer) → done; completing it resolves the alert.
  API: `GET/POST /api/maintenance`, `PATCH /api/maintenance/{id}`.

## Speed and load changes

A baseline learned at one speed/load used to raise false alarms as soon as the machine ran at another one.
Machine types now declare **operating channels** (`config/machines/cnc_mill.json`: `rpm` ±150, `load_pct` ±8):

- A part is scored only against a baseline learned at the current operating point.
- At a speed/load it has not learned, it shows **C (not learned yet)** instead of M/O/F.
- While speed/load is changing, scoring pauses until it settles.
- After the machine has run normally at the new point for the warmup period, an engineer clicks
  **Learn this operating point** (`POST /api/machines/{id}/learn-operating-point`), or set
  `FORGE_AUTO_LEARN_OPERATING_POINTS=1` to learn new points automatically.

Trade-off: a part at an unlearned point is not monitored, so a fault there is not caught until the point is learned.
Auto-learn closes that gap but would learn a fault that starts at the same moment as a speed/load change.
Use commanded values (setpoints) as operating channels: a fault that moves one of them looks like a new operating point.
Measured with `evaluation/operating_regimes.py`; results in `reports/operating_points_*.json`.

## MQTT ingest

Set `FORGE_MQTT_URL` (e.g. `mqtt://user:pass@broker:1883`, or `mqtts://` for TLS) and FORGE subscribes to
`FORGE_MQTT_TOPIC` (default `forge/+/telemetry`; the `+` level is the machine id). Payloads are JSON, either
`{"ts": 1765000000.2, "channels": {"rpm": 3200, "motor_temp": 61.2}}` or a flat `{"rpm": 3200, "motor_temp": 61.2}`
(`ts` defaults to receive time). Messages go through the same validation, storage and scoring as `POST /api/ingest`.
Device keys do not apply: protect the topic with broker authentication and ACLs.

Try it locally:

```bash
FORGE_MQTT_URL=mqtt://mqtt:1883 FORGE_SIMULATOR=0 docker compose --profile mqtt up --build
python edge/edge_node_sim.py --mqtt mqtt://localhost:1883 --machine lathe_01   # needs: pip install paho-mqtt
```

Connection state and counters: `/health` (`mqtt`), `/api/ingest/status`, and `forge_mqtt_*` in `/metrics`.

## Export & monitoring

*History* has **Export CSV** buttons (`/api/alerts/export.csv`, `/api/history/{machine}/risk.csv`).
`GET /metrics` serves Prometheus metrics: ingest counts and latency, machine and per-part risk, unresolved alerts.
With `FORGE_REQUIRE_AUTH=1` it needs a Bearer token.

## Local Qwen2.5 (`llama.cpp`) Setup (Optional)

Judges can run FORGE **with zero local LLM setup** (`FORGE_EXPLAIN_LLM=0` default, using deterministic template explanations), or enable local Qwen2.5 explanations:

1. **Obtain GGUF weights** (not committed to git) into `models/`, e.g.:
   - `models/qwen2.5-3b-instruct-q4_k_m.gguf` (or `models/qwen2.5-1.5b-instruct-q4_k_m.gguf`)
2. **Start `llama-server` on port `8080`:**
   ```bash
   ./llama.cpp/build/bin/llama-server \
     -m models/qwen2.5-3b-instruct-q4_k_m.gguf \
     --alias qwen2.5-3b-instruct \
     --host 127.0.0.1 --port 8080 -c 2048
   ```
3. **Configure `.env`:**
   ```env
   FORGE_EXPLAIN_LLM=1
   FORGE_EXPLAIN_PROVIDER=llama.cpp
   FORGE_EXPLAIN_MODEL=qwen2.5-3b-instruct
   FORGE_EXPLAIN_ENDPOINT=http://127.0.0.1:8080/v1/chat/completions
   FORGE_EXPLAIN_TIMEOUT=20
   ```
4. Verify `/health` reports `"local_llm_reachable": true`. If `llama-server` is stopped or unreachable, FORGE automatically falls back to `template` without errors.

## Virtual Sensor Laboratory

Software-only deterministic telemetry and fault generator (`backend/app/virtual_lab/`) with independent `SeedSequence` streams (`seed`, `noise_seed`, `phase_seed`, `fault_seed`):

```bash
cd backend && venv/bin/python -m app.virtual_lab --list-scenarios
```

## Tests

Activate the backend virtualenv from the repo root and run `pytest`:

```bash
source backend/venv/bin/activate
pytest -q backend/tests
./scripts/smoke_demo.sh
```

Latest verified suite: **`154 passed, 0 failed, 0 skipped, 0 warnings`** (`backend/venv/bin/pytest -q backend/tests`).

### Raw Data & Optional Preprocessing
- **Raw HUST `.mat` files** (~665 MB, CC BY 4.0, DOI `10.17632/cbv7jyx4p9`) are **not** committed to git.
- Place them in `data/raw/hust/` (or run `python -m data_tools.download_data`) and preprocess via:
  ```bash
  python -m data_tools.preprocess_hust
  python -m data_tools.preprocess_ai4i
  ```

## Performance & Validation Results (Software-Only)

- **Sustained Throughput (Phase 16):** Sustains `30 Hz` aggregate (`1×30 Hz` = `29.74 pps`, `3×10 Hz` = `29.79 pps`, `0` queue backlog) and saturates at `37.86–43.82 pps` aggregate under `50–150 Hz` offered load with `0` dropped packets.
- **Database Retention (10-min isolated DB test):** `535,428` raw rows @ `49.5 pps`, `0` lock errors, `max_db_mb=18.16 MB`, `max_wal_mb=5.36 MB`.
- **Fault Detection (Synthetic VLab, 5 seeds):** `97.07%–98.05%` `M+` TPR across all `7` fault types; `0.45%–3.64%` steady-state healthy `M+` FPR.

## Known Limitations & Future Hardware Requirements

- **No physical hardware validation:** All real-time tests use synthetic signals (`VirtualMachineGenerator`) or offline datasets (`HUST`, `AI4I`). Physical CNC/accelerometer pilot validation is required before industrial deployment.
- **Operating-condition ramps:** Continuous RPM/load transitions (`gradual_load_shift`, `rpm_ramp`) trigger `78.86%–80.91%` `M+` FPR under single-operating-point baselines.
- See [docs/deployment.md](docs/deployment.md), [reports/final_review_summary.md](reports/final_review_summary.md), and [reports/final_risk_register.md](reports/final_risk_register.md) for full details.

## Documentation
- [docs/data.md](docs/data.md) — Dataset provenance, quality audit, and preprocessing
- [docs/benchmark.md](docs/benchmark.md) — Train/val/test evaluation, CIs, and reproduce commands
- [docs/deployment.md](docs/deployment.md) — Installation, configuration, backup/recovery, and troubleshooting
- [docs/limitations.md](docs/limitations.md) — Known detection, transfer, and attribution limitations
- [docs/handoff.md](docs/handoff.md) — Current build status and reproduction guide
