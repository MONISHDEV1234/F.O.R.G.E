# F.O.R.G.E. v4.0 — Project Handoff

## 1. What Is Built
- **Phases 0–1 (Foundations & Ingest):** FastAPI + Pydantic backend, SQLite WAL storage, device-key auth, `POST /api/ingest` contract, stateful validation (duplicate / out-of-order / flatline), simulator, CSV, and edge-node connectors.
- **Phase 2 (Data & Replay):** HUST (`51,200 Hz`, 19 features: 7 time + 5 FFT + 7 Hilbert envelope, plus 1 real recorded 5,120-sample `float32` waveform window per file in `data/processed/hust_features.npz`, `3.1 MB`) and AI4I 2020 (CC BY 4.0, synthetic, 10,000 rows) preprocessing scripts and `HustReplayConnector`.
- **Phase 3 (Unsupervised ML Pipeline):** Per-part `PartIsolationForest` (using the **19-feature direct model** for `hust_bearing` to match the benchmark; the 7-stat rolling expansion for simulated `cnc_mill` parts is **experimental, unbenchmarked**), `MachineBaselineEngine` with `baseline_coverage` indicator, `0–100` heuristic risk index (not probability), Z-score feature attribution, NAMUR NE 107 mapping (`N/M/O/F/C` fixed cutoffs on the training-calibrated risk index), and deterministic template explanations.
- **Phase 4 (3D Twin & Dashboards):**
  - Backend: `GET /api/parts/{machine_id}`, `GET /api/stream/{machine_id}` (SSE), `POST /api/stream/replay/{preset}` (`nominal | inner | outer | ball` on HUST 6206), sensor-health flags, and template explanations.
  - Frontend: Fleet page, MachineTwin page with procedural CNC mill (`cnc_mill.json` named groups, click-to-fade housing + camera fly-in, pulsing `O`/`F` parts, `useMachineStream` ref + `requestAnimationFrame`, Risk Index, NAMUR badge, `"Features Deviating Most"` attribution bars, Data Source & Baseline Coverage badges, History page).

## 2. Roadmap (Not Built)
- CfC (`Δt`) time-gap forecaster
- Local LLM (`llama-cpp-python`) explanation polisher & validator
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
cd frontend && npm test && npm run build
```

## 4. How to Reproduce Every Benchmark Number
Run from the repository root with `backend/venv` activated:

```bash
python -m data_tools.evaluate_hust
python -m data_tools.diagnose_hust_caveats
python -m data_tools.replay_hust_e2e
python -m data_tools.compare_hust_features
```
