# F.O.R.G.E. v4.0 — Quickstart & Architecture

Offline-first industrial machine-health platform: per-part unsupervised anomaly detection (`IsolationForest`), Z-score feature attribution, NAMUR NE 107 status mapping, and hardware-ready `/api/ingest` pipeline.

## Setup (Linux)

```bash
./setup.sh
```

This creates `.env` from `.env.example`, sets up `backend/venv`, installs Python and Node dependencies, and creates `data/raw/` and `data/processed/`.

## Run

```bash
./run.sh
```

- Backend API: `http://127.0.0.1:8000` (`/docs`, `/health`, `/api/ingest`, `/api/machines`, `/api/alerts`)
- Frontend UI: `http://127.0.0.1:5173`

## Architecture & ML Pipeline

1. **Ingestion (`POST /api/ingest`):** Authenticates `X-Device-Key`, validates finite timestamps and `1..64` finite channels against `CHANNEL_RANGES`, checks duplicate/out-of-order/flat-line packets, and persists raw telemetry to SQLite WAL (`telemetry`).
2. **Feature Extraction:** Per-`(machine_id, part_id)` `5.0 s` rolling windows compute `7` deterministic statistics per sensor (`mean, std, min, max, rms, roc, crest`; `126` features across `6` `cnc_mill` parts).
3. **Anomaly Detection:** `MachineBaselineEngine` trains per-part `PartIsolationForest` (`n_estimators=150, contamination=0.02`) on healthy warmup windows (`BASELINE_WARMUP_SAMPLES=200`), smooths risk with `EMA_ALPHA=0.25`, and maps to NAMUR NE 107 (`N < 35 <= M < 55 <= O < 80 <= F`, `C` while collecting).
4. **Optional Local LLM Explanations:** `generate_explanation()` supports `llama.cpp` (`127.0.0.1:8080`) with strict schema/grounding validation and automatic deterministic template fallback.

## Configuration & Deployment

See [docs/deployment.md](docs/deployment.md) and `.env.example` for `.env` variables, SQLite WAL hot backup/restore, `llama.cpp` setup, and troubleshooting.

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

Latest verified suite: **`147 passed, 0 failed, 4 warnings`** (`backend/venv/bin/pytest -q backend/tests`).

### Raw Data & Skipped Tests
- **Raw HUST `.mat` files** (~665 MB, CC BY 4.0, DOI `10.17632/cbv7jyx4p9`) are **not** committed to git.
- Place them in `data/raw/hust/` (or run `python -m data_tools.download_data`) and preprocess via:
  ```bash
  python -m data_tools.preprocess_hust
  python -m data_tools.preprocess_ai4i
  ```

## Performance & Validation Results (Software-Only)

- **Sustained Throughput (Phase 15):** `29.75 pps` (1 machine @ 30 Hz, avg `13.48 ms`), `29.50 pps` (3 machines @ 30 Hz, avg `38.41 ms`), `29.54 pps` (5 machines @ 30 Hz, avg `60.99 ms`) with `0` errors and `100%` SQLite persistence.
- **Fault Detection (Synthetic VLab, 5 seeds):** `97.07%–98.05%` `M+` TPR across all `7` fault types; `0.45%–3.64%` steady-state healthy `M+` FPR.

## Known Limitations & Future Hardware Requirements

- **No physical hardware validation:** All real-time tests use synthetic signals (`VirtualMachineGenerator`) or offline datasets (`HUST`, `AI4I`). Physical CNC/accelerometer pilot validation is required before industrial deployment.
- **Operating-condition ramps:** Continuous RPM/load transitions (`gradual_load_shift`, `rpm_ramp`) trigger `78.86%–80.91%` `M+` FPR under single-operating-point baselines.
- See [reports/final_review_summary.md](reports/final_review_summary.md) and [reports/final_risk_register.md](reports/final_risk_register.md) for the complete review package.

## Documentation
- [docs/data.md](docs/data.md) — Dataset provenance, quality audit, and preprocessing
- [docs/benchmark.md](docs/benchmark.md) — Train/val/test evaluation, CIs, and reproduce commands
- [docs/deployment.md](docs/deployment.md) — Installation, configuration, backup/recovery, and troubleshooting
- [docs/limitations.md](docs/limitations.md) — Known detection, transfer, and attribution limitations
- [docs/handoff.md](docs/handoff.md) — Current build status and reproduction guide
