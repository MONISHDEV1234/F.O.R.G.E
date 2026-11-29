# F.O.R.G.E. v4.0 — Project Handoff

## 1. What Is Built
- **Phases 0–1 (Foundations & Ingest):** FastAPI + Pydantic backend, SQLite WAL storage, device-key auth, `POST /api/ingest` contract, stateful validation (duplicate / out-of-order / flatline), simulator, CSV, and edge-node connectors.
- **Phase 2 (Data & Replay):** HUST (`51,200 Hz`, 19 features: 7 time + 5 FFT + 7 Hilbert envelope) and AI4I 2020 (CC BY 4.0, synthetic, 10,000 rows) preprocessing scripts and `HustReplayConnector`.
- **Phase 3 (Unsupervised ML Pipeline):** Per-part `PartIsolationForest` (using the **19-feature direct model** for `hust_bearing` to match the benchmark; the 7-stat rolling expansion for simulated `cnc_mill` parts is **experimental, unbenchmarked**), `MachineBaselineEngine` with `baseline_coverage` indicator, `0–100` heuristic risk index (not probability), Z-score feature attribution, NAMUR NE 107 mapping (`N/M/O/F/C` fixed cutoffs on the training-calibrated risk index), and 72 backend tests.

## 2. What Is Not Built Yet
- **Phase 4 (unreviewed draft):** An early frontend draft (~1,400 lines in `frontend/src/`) was scaffolded prior to confirmation and is **unreviewed** — `tsc`, `vitest`, and `vite build` have **not** been run yet because `node`/`npm` is not installed (`mise install node` required). Do not treat Phase 4 as complete or verified.
- **Phases 5–8:** CfC forecaster (`Δt`), local LLM (`llama-cpp-python`) explanation polisher + validator, packaging.
- **Roadmap (out of scope):** Modbus, OPC UA, CMMS, real ESP32 hardware testing, model fine-tuning.

## 3. How to Run
From the repository root (with `backend/venv` activated via `source backend/venv/bin/activate`):

```bash
./setup.sh        # First-time setup
./run.sh          # Start backend (:8000) and frontend (:5173)
pytest -q backend/tests
```

## 4. How to Reproduce Every Benchmark Number
Run from the repository root with `backend/venv` activated:

```bash
# Primary (3-load rotation + pooled) & Secondary (cross-bearing) with 95% file-bootstrap CIs
python -m data_tools.evaluate_hust

# 133-feature rolling pipeline, Protocol 3 (2-load coverage + CIs), missed outer audit, BPFO/BPFI/BSF
python -m data_tools.diagnose_hust_caveats

# Real HUST 6206 end-to-end replay through POST /api/ingest (writes docs/hust_replay_*.csv|json)
python -m data_tools.replay_hust_e2e

# Window length (0.1s / 0.5s / 1.0s) & envelope-feature ablation
python -m data_tools.compare_hust_features
```
