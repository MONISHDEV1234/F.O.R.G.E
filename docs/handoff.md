# F.O.R.G.E. v4.0 — Project Handoff

## 1. What Is Built
- **Phases 0–1 (Foundations & Ingest):** FastAPI + Pydantic backend, SQLite WAL storage, device-key auth, `POST /api/ingest` contract, stateful validation (duplicate / out-of-order / flatline), simulator, CSV, and edge-node connectors.
- **Phase 2 (Data & Replay):**
  - **HUST Bearing (`spindle`):** `51,200 Hz`, 19 features (7 time + 5 FFT + 7 Hilbert envelope) + real recorded 5,120-sample `float32` waveform windows in `data/processed/hust_features.npz` (`8.5 MB`).
  - **MaFaulDa UFRJ (`drive_motor`):** `50,000 Hz`, column 2 (underhang radial accelerometer), same 19-feature style + sample 1,024-sample waveform excerpts + file-level normal train/test splits in local/gitignored `data/processed/mafaulda_features.npz` (`0.71 MB`) via `data_tools/preprocess_mafaulda.py` (unbenchmarked replay; `?mode=offline-sim` is always labeled `SIMULATED PLAYBACK`).
  - **UCI AI4I 2020 (`tool_holder`):** CC BY 4.0, published synthetic benchmark (no time axis, replayed with synthetic timestamps) in `data/processed/ai4i_features.npz` (`151 KB`).
  - **Simulated (`ball_screw`, `coolant`, `electrical_cabinet`, and nominal multi-part streams):** labeled `SIMULATED`.
- **Phase 3 (Unsupervised ML Pipeline):** Per-part `PartIsolationForest` (19-feature direct model for `hust_bearing` and `mafaulda`; 7-stat rolling expansion for simulated parts is **experimental, unbenchmarked**), `MachineBaselineEngine` with per-part `baseline_coverage`, `baseline_bands`, `0–100` heuristic risk index (not probability), Z-score feature attribution, NAMUR NE 107 mapping, deterministic template explanations, and one-line `"what to do"` recommendations from `backend/config/machines/cnc_mill.json`.
- **Phase 4 (Auto-Twin 3D & Dashboards):**
  - Backend: `GET /api/parts/{machine_id}`, `GET /api/stream/{machine_id}` (SSE), `GET /api/stream/scenarios`, `POST /api/stream/scenario/{scenario_id}`, `POST /api/stream/replay/{preset}`, `POST /api/admin/simulator/override`.
  - Frontend: Auto-generated status headline, auto-focus camera (flies to worst faulty component, overview when normal, pauses on manual click with `"Resume auto"`), non-overlapping projected floating labels (no `<Html>` portal), ranked **Components (worst first)** list, per-component cards (ring gauge, trend sparkline, sensor baseline bands with `σ` deviation, `"Features Deviating Most"`, template explanation + `"What to do"`), unified **Scenario** dropdown, **Advanced / engineer** drawer (manual sliders + `?mode=offline-sim` toggle), and persistent offline-sim banner.

## 2. Roadmap (Not Built)
- CfC (`Δt`) time-gap forecaster
- Local LLM (`llama-cpp-python`) explanation polisher & validator (experimental scaffolding only, disabled by default)
- Fine-tuning, IMS dataset integration, RAG
- Modbus, OPC UA, CMMS integration, real ESP32 hardware testing

## 3. How to Run
From the repository root:

```bash
./setup.sh        # First-time setup (creates .env, backend/venv, installs npm deps)
./run.sh          # Start backend (:8000) and frontend (:5173)
```

Tests:
```bash
backend/venv/bin/pytest -q backend/tests
cd frontend && npm test -- --run && npm run build
./scripts/smoke_demo.sh
```

## 4. How to Reproduce Every Benchmark Number
Run from the repository root with `backend/venv` activated:

```bash
python -m data_tools.evaluate_hust
python -m data_tools.diagnose_hust_caveats
python -m data_tools.replay_hust_e2e
python -m data_tools.compare_hust_features
```
