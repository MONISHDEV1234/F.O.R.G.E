# F.O.R.G.E. v4.0 — Pitch Claims & Judge Q&A (One-Page Reference)

## (a) Numbers Allowed (Sourced from `docs/benchmark.md` Only)
- **Pooled Primary HUST (19 features, 3-load rotation, `150.0 s` normal, `84.3%` fault prevalence):**
  - AUROC: **`0.9663`** (`95%` file-bootstrap CI: `[0.9125, 0.9978]`)
  - Window FAR (normal): **`7.10%`** (`95%` CI: `[0.84%, 15.58%]`, `27` false episodes in `150.0 s`)
  - Fault Recall (window): **`93.37%`** (`95%` CI: `[88.69%, 97.39%]`, `82 / 84` fault files detected)
  - Weakest class: `outer` at **`80.17%`** (`[61.14%, 97.76%]`; missed `O602.mat` and `O802.mat`)
- **Cross-Bearing Stress Test (Protocol 2):** AUROC `0.9923`, but **`38.27%` window FAR** (`23` episodes in `60.0 s`).
- **2-Load Coverage (Protocol 3):** Pooled AUROC `0.9628` `[0.8910, 0.9994]`, Normal NAMUR `M` `6.26%`, Normal FAR (`O/F`) `10.18%`, Fault Recall `100.00%`; training on `00+02 → 04` drops `04` NAMUR `M` to `1.81%`.

## (b) Claims NOT to Make
- Do **not** quote an hourly false-alarm rate (`FA/hr`) — `150.0 s` of normal data is too short.
- Do **not** quote `100%` secondary/Protocol-3 recall without stating the `38.27%` / `10.18%` normal FAR.
- Do **not** call the Risk Index (`0–100`) a "probability" or call Z-score attribution a "fault-type classifier".
- Do **not** claim CfC forecasting, IMS, RAG, Modbus, OPC UA, or real ESP32 hardware are built — they remain roadmap items. The local LLM and CNN code paths below are experimental scaffolding only; no trained model artifact or performance result is available yet.

## (c) Honest Limitations to State Proactively
1. Detection is condition-dependent (Rotation 2 FAR = `18.39%`; `O602` and `O802` missed in Rotation 3).
2. Held-out normal data is small (`150.0 s` total across 15 files).
3. Thresholds do not transfer across bearing geometries (`38.27%` FAR in cross-bearing test) — per-machine baselines are required.
4. Multi-sensor `cnc_mill` 133-feature rolling path is **experimental, unbenchmarked** (only HUST 19-feature bearing data is benchmarked).

## (d) Answers to Likely Judge Questions
- **Zero-label training:** Each part trains an unsupervised `IsolationForest` solely on healthy baseline windows collected from that machine; no failure labels are needed.
- **Why not an LSTM?** An LSTM requires large labeled or long continuous run-to-failure sequences and heavier inference. Per-part `IsolationForest` + Z-score attribution runs in milliseconds on CPU, needs ~10–20 s of healthy warmup, and explains which features deviated.
- **Circular evaluation:** All HUST splits are strictly **by file** (never by window), using 3-way train/val/test rotations, validation-calibrated thresholds, and file-level bootstrap CIs.
- **Hardware readiness:** One `POST /api/ingest` contract accepts simulator, HUST replay, CSV, and `edge/edge_node_sim.py` HTTP streams with device-key auth and timestamp validation.
- **Offline operation:** Runs 100% locally (FastAPI + SQLite WAL + scikit-learn + React/Three.js); verified in a network-isolated environment with Wi-Fi off.
- **What is real vs simulated:**
  - `spindle`: real HUST bearing lab recordings (`51,200 Hz`) in `data/processed/hust_features.npz` (`8.5 MB`) — benchmarked in `docs/benchmark.md`.
  - `drive_motor`: real MaFaulDa (UFRJ) rotating-machinery recordings (`50,000 Hz`, normal, imbalance & horizontal misalignment only; no license stated on source page; raw files not redistributed) in local/gitignored `data/processed/mafaulda_features.npz` (`1.79 MB`, `49/49` normal + seeded random `24/333` imbalance + `24/197` horizontal_misalignment, `seed=42`). Benchmarked in `docs/benchmark.md` (§5): **not reliably detected by the current features**, and anomaly scores **track shaft speed** (`AUROC 0.8134` / `0.7175` separating above-median vs below-median normal speeds in P2; `r = -0.817` / `-0.525` in P1). Results swing strongly with the split (earlier `b4fb683` `0.9060` and `611b028` `0.4616` / `0.8555` are superseded); under validation-only selection (`<= 1` false episode/min on val normal), P1 fails (`AUROC 0.4302` `base_19` with `13` eps in `85.0 s`, `0.3336` `sync_30` with `6.16%` recall), and P2 yields `30.62%` recall (`7` eps in `80.0 s`, `base_19`) and `48.96%` recall (`3` eps in `80.0 s`, `sync_30`, `26.58%` on `horizontal_misalignment`) with overlapping AUROC CIs (`[0.7612, 0.9521]` vs `[0.7880, 0.9643]`).
  - `tool_holder`: UCI AI4I 2020 (`published synthetic` benchmark, no time axis, replayed with synthetic timestamps) in `data/processed/ai4i_features.npz` (`151 KB`).
  - `ball_screw`, `coolant`, `electrical_cabinet`: `SIMULATED` physics-based telemetry.
  - Offline fallback (`?mode=offline-sim`): deterministic browser-scripted playback with persistent `"SIMULATED PLAYBACK — scripted scenario, not live model output"` banner.

## (e) EXPERIMENTAL Only — Evidence and Allowed Wording

- **Fault-type CNN hint:** The `FORGE_CNN_HINT=1` integration runs only after an existing spindle alarm and cannot change the risk index, detector, or NAMUR state. Evidence currently consists of `data_tools/audit_hust_raw.py` confirming 99 local files and documenting that bearing 6204 lacks two classes, plus code-level tests with a tiny mock ONNX fixture. No trained CNN metrics exist; do not claim it beats logistic regression, random forest, or chance. Reproduce the raw audit with `backend/venv/bin/python -m data_tools.audit_hust_raw --raw-dir data/raw/hust`.
- **Local explanation LLM:** Experimental provider/validator/fallback code is disabled by default. Evidence currently consists of mock-provider tests and a 72-row synthetic dataset generator; no base model was selected, no weights were downloaded, and no comparison to template-only exists. Do not claim fluent text improves acceptance or quality. All synthetic training/evaluation cases must be labeled synthetic.

## (f) How to Answer Frequency Questions (From `docs/frequency_facts.md`)

- **Sampling rates & windows:** HUST is `51,200 Hz` (`512,000 / 51,200 = 10.000 s`; the `.mat` `fs` field `~22–25` is NOT the sampling rate). MaFaulDa is `50,000 Hz`. Both use `0.100 s` windows (`5,120` / `5,000` samples), `50%` overlap, `10.0 Hz/bin` FFT resolution, and `25,600 Hz` / `25,000 Hz` Nyquist.
- **Replay rate vs sampling rate:** The UI replays precomputed feature windows (`~33–40` windows/s paced, `10 Hz` SSE stream), not raw `51.2 kHz` samples.
- **Bearing fault frequencies (`6204–6208`):** Per the HUST paper (`10.1186/s13104-023-06400-4`), `.mat` `fs` is the steady-state shaft frequency in Hz (`~24.8 Hz` / `1,490 RPM` at `0 W` down to `~22.9 Hz` / `1,373 RPM` at `400 W` due to motor slip), while `.mat` `rpm` is the run-up ramp channel (`740.2 RPM` median). Specific fault frequencies (e.g., `6206` at `400 W` `.mat fs = 22.88 Hz`: `BPFO ≈ 81.6 Hz`, `BPFI ≈ 124.3 Hz`, `BSF ≈ 52.9 Hz`) still depend on **assumed** $\alpha = 0^\circ$.
- **Attribution honesty:** Under both `25.0 Hz` (assumed `1,500 RPM`) and `22.88 Hz` (`400 W` `.mat fs` median), `inner` (`I604`) hits `env_band_1 (100–300 Hz)` containing `BPFI`, `ball` (`B604`) hits `env_band_2` harmonics, and `outer` (`O604`) hits `fft_band_4 (10–25.6 kHz)` — which also lights up on normal `400 W` load (`N604`). Attribution is **not** a fault-type diagnosis.
- **Unknowns (`TODO`):** Exact bearing contact angle $\alpha$ (assumed `0°`) and measured live SSE rate outside the sandbox (`STREAM_HZ = 10` configured).
