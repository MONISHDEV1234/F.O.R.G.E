# F.O.R.G.E. v4.0 — Quickstart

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

- Backend API: `http://127.0.0.1:8000` (`/docs`, `/health`, `/api/ingest`, `/api/machines`)
- Frontend UI: `http://127.0.0.1:5173`

## Tests

Activate the backend virtualenv from the repo root and run `pytest`:

```bash
source backend/venv/bin/activate
pytest -q backend/tests
./scripts/smoke_demo.sh
```

### Raw Data & Skipped Tests
- **Raw HUST `.mat` files** (~665 MB, CC BY 4.0, DOI `10.17632/cbv7jyx4p9`) are **not** committed to git.
- Place them in `data/raw/hust/` (or run `python -m data_tools.download_data`) and preprocess via:
  ```bash
  python -m data_tools.preprocess_hust
  python -m data_tools.preprocess_ai4i
  ```
- Without `data/raw/hust/`, the **7 raw-file tests** in `TestTrainTestSplit` (`backend/tests/test_data_tools.py`) skip cleanly with an explicit reason (`65 passed, 7 skipped`); all core logic (including `TestSyntheticHustFixture`, labeled synthetic) still runs.

## Documentation
- [docs/data.md](docs/data.md) — Dataset provenance, quality audit, and preprocessing
- [docs/benchmark.md](docs/benchmark.md) — Train/val/test evaluation, CIs, and reproduce commands
- [docs/limitations.md](docs/limitations.md) — Known detection, transfer, and attribution limitations
- [docs/handoff.md](docs/handoff.md) — Current build status and reproduction guide
