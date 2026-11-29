# F.O.R.G.E. v4.0 — Benchmark & Evaluation Report

> **Policy:** Every number in this document comes directly from a runnable script in this repository.
> Recall is always reported alongside false-alarm rate (FAR) and class prevalence, with 95%
> bootstrap confidence intervals computed over **files** (not windows). Held-out normal durations
> (`50.0 s`–`150.0 s`) are too short to extrapolate an hourly false-alarm rate, so event-level
> false alarms are reported as raw episode counts over exact normal seconds.

---

## 1. HUST Bearing Dataset Evaluation

**Reproduce command:**
```bash
cd /home/dark/Documents/FORGE/forge
backend/venv/bin/python data_tools/evaluate_hust.py
```

**Model & Feature Configuration:**
- **Features:** 19 per window (7 time-domain + 5 FFT bands + 7 Hilbert envelope-spectrum features) at `51,200 Hz`, `5,120` samples (`0.100 s`), `50%` overlap (`2,560`-sample hop).
- **Detector:** `StandardScaler` + `IsolationForest(n_estimators=200, random_state=42)` trained strictly on `normal` windows (unsupervised).
- **Threshold calibration:** Percentile `q` of held-out **validation** `normal` anomaly scores (`-decision_function`), replacing sklearn's `contamination` parameter.
- **Persistence rule:** Alarm episode triggers on a `0 → 1` transition when at least `k` of the last `n` windows exceed the calibrated threshold.
- **Confidence intervals:** 1,000-iteration bootstrap **over files** (`seed=42`, 2.5th–97.5th percentiles).

---

### 1.1 Protocol 1 — Primary (Per-Bearing, Cross-Load, 3-Load Rotation)

Each bearing model (`6204`–`6208`) learns its own healthy baseline from a single load, calibrates `(q, k, n)` on a second load, and is evaluated once on the third load. All 3 load rotations are run so every normal and fault file is tested exactly once.

| Rotation | Train (`normal`) | Val (`normal + faults`) | Test (`normal + faults`) | Val Selected `(q, k, n)` |
|---|---|---|---|---|
| **1** | `00` (5f, 995w) | `02` (5f+28f) | `04` (5f/995w/`50.0 s` + 28f/5,212w) | `p99` (`0.18205`), `k=3, n=5` |
| **2** | `02` (5f, 995w) | `04` (5f+28f) | `00` (5f/995w/`50.0 s` + 28f/5,504w) | `p99` (`0.21816`), `k=3, n=5` |
| **3** | `04` (5f, 995w) | `00` (5f+28f) | `02` (5f/995w/`50.0 s` + 28f/5,295w) | `p90` (`0.21825`), `k=3, n=5` |

#### Per-Rotation Held-Out Test Results

| Rotation | Prevalence (fault) | AUROC `[95% CI]` | Window FAR `[95% CI]` | Event False Alarms (`k=3, n=5`) | Fault Recall `[95% CI]` | Files Detected | Weakest Class |
|---|---|---|---|---|---|---|---|
| **1 (`@04`)** | `84.0%` (`5,212/6,207`) | `0.9969` `[0.9894, 1.0000]` | `2.41%` `[0.00%, 7.24%]` | `2` episodes in `50.0 s` | `99.50%` `[98.67%, 100.00%]` | `28/28` | `outer` (`97.69%`) |
| **2 (`@00`)** | `84.7%` (`5,504/6,499`) | `0.9360` `[0.8234, 0.9972]` | `18.39%` `[1.61%, 39.51%]` | `25` episodes in `50.0 s` | `93.90%` `[85.84%, 99.84%]` | `28/28` | `outer` (`81.91%`) |
| **3 (`@02`)** | `84.2%` (`5,295/6,290`) | `0.9983` `[0.9960, 1.0000]` | `0.50%` `[0.00%, 1.11%]` | `0` episodes in `50.0 s` | `86.78%` `[76.78%, 95.94%]` | `26/28` | `outer` (`60.90%`) |

#### Pooled Held-Out Test Results (All 3 Rotations Combined)
- **Test set size:** `15` normal files (`2,985` windows, `150.0 s` of normal data) + `84` fault files (`16,011` windows); **fault prevalence = `84.3%`** (`16,011 / 18,996`).
- **AUROC:** `0.9663` (`95%` file-bootstrap CI: `[0.9125, 0.9978]`)
- **Window FAR (normal):** `7.10%` (`95%` CI: `[0.84%, 15.58%]`)
- **Event false alarms (`k=3, n=5`):** `27` false episodes in `150.0 s` of held-out normal data *(note: `150.0 s` is too small to estimate an hourly rate)*.
- **Overall Fault Recall (window):** `93.37%` (`95%` CI: `[88.69%, 97.39%]`)
- **Fault Files Detected (`k=3, n=5`):** `82 / 84`

| Fault Class | Test Files | Test Windows | Recall | 95% File-Bootstrap CI |
|---|---:|---:|---:|---:|
| `inner` | 15 | 2,985 | `99.16%` | `[97.59%, 100.00%]` |
| `outer` *(weakest)* | 15 | 2,985 | `80.17%` | `[61.14%, 97.76%]` |
| `ball` | 12 | 2,026 | `98.77%` | `[96.90%, 100.00%]` |
| `inner_ball` | 12 | 2,407 | `98.96%` | `[96.93%, 100.00%]` |
| `inner_outer` | 15 | 2,985 | `94.27%` | `[82.81%, 100.00%]` |
| `outer_ball` | 15 | 2,623 | `91.46%` | `[79.17%, 100.00%]` |

**Weakest class & file-level misses:**
`outer` is the weakest class (`80.17%` pooled recall, `60.90%` in Rotation 3 when training on 400 W `N@04`). The largest misses occur in:
- `O602.mat` (`outer`, Rot 3): `1.01%` (`197/199` missed, `0` episodes — completely missed)
- `O802.mat` (`outer`, Rot 3): `3.52%` (`192/199` missed, `0` episodes — completely missed)
- `O800.mat` (`outer`, Rot 2): `9.55%` (`180/199` missed, `1` episode)
- `IO502.mat` (`inner_outer`, Rot 3): `14.07%` (`171/199` missed, `3` episodes)
- `OB800.mat` (`outer_ball`, Rot 2): `38.69%` (`122/199` missed, `9` episodes)
- `OB802.mat` (`outer_ball`, Rot 3): `49.25%` (`101/199` missed, `14` episodes)

---

### 1.2 Protocol 2 — Secondary (Cross-Bearing Stress Test)

Tests zero-shot transfer across bearing geometries without per-machine calibration.

- **Train (6 files, 1,194 windows):** `normal` of bearings `6204` + `6205` (`N400–N504`).
- **Validation (21 files, 4,071 windows):** `normal` (3f/597w) + all faults (18f/3,474w) of bearing `6206`. Selected: `p99` (`threshold = 0.07542`), `k=3, n=5` (Val FAR `1.01%`, `0` episodes in `30.0 s`, Val Recall `100.00%`).
- **Test (42 files, 8,023 windows):** `normal` (6f, `1,194` windows, `60.0 s`) + all faults (36f, `6,829` windows) of bearings `6207` + `6208`. **Fault prevalence = `85.1%`**.

**Held-Out Test Results:**
- **AUROC:** `0.9923` (`95%` file-bootstrap CI: `[0.9805, 1.0000]`)
- **Window FAR (normal):** `38.27%` (`95%` CI: `[11.22%, 69.69%]`)
- **Event false alarms (`k=3, n=5`):** `23` false episodes in `60.0 s` of held-out normal data *(too short to estimate an hourly rate)*.
- **Overall Fault Recall (window):** `100.00%` (`95%` CI: `[100.00%, 100.00%]`), `36/36` fault files detected (all 6 fault classes `100.00%` `[100.00%, 100.00%]`).

> **Limitation of cross-bearing transfer:** Secondary-protocol recall (`100.00%`) at `38.27%` FAR is **not** evidence of good detection. Because bearings `6207` and `6208` are physically larger than `6204`–`6206`, their healthy vibration baseline exceeds the `6206`-calibrated threshold (`0.07542`), causing `38.27%` false alarms on normal operation. This demonstrates why per-machine baseline calibration (Protocol 1) is required.

---

### 1.3 Window Length & Envelope Feature Ablation (Reference)

**Reproduce command:**
```bash
cd /home/dark/Documents/FORGE/forge
backend/venv/bin/python data_tools/compare_hust_features.py
```

Adding the 7 Hilbert envelope-spectrum features to `0.1 s` (`5,120` samples) improves Primary AUROC (`0.9920 → 0.9986`) and Secondary fault recall (`88.85% → 99.47%`). Note that the worse FAR observed at `0.5 s` and `1.0 s` in that script is **confounded by the reduced number of training windows per file** (~39 or ~19 vs 199), not proof that longer windows are inherently worse.

---

## 2. End-to-End Phase 3 Pipeline Proof (Real HUST Replay via `/api/ingest`)

**Reproduce command:**
```bash
cd /home/dark/Documents/FORGE/forge
backend/venv/bin/python data_tools/replay_hust_e2e.py
```

**Saved outputs:**
- Per-window trace (745 rows): `docs/hust_replay_trace.csv`
- Summary JSON: `docs/hust_replay_summary.json`

### 2.1 How NAMUR Thresholds Are Derived from the Training Distribution

In `backend/app/ml/isolation_forest.py` (`PartIsolationForest._calibrate_risk`) and `backend/app/ml/namur.py` (`map_namur`):
1. During `collecting`, `PartIsolationForest.fit(X_healthy)` computes the Isolation Forest anomaly score `s = -decision_function(X_scaled)` across all healthy training windows and stores `healthy_median = median(s)` and `healthy_iqr = max(p75(s) - p25(s), 0.02)`.
2. Incoming windows are normalized relative to the healthy training distribution via `z_if = (s - healthy_median) / max(healthy_iqr, 0.05)` (combined with bounded RMS Z-score `rms_z` if `rms_z > 2.8`, and capped at `z_eff <= 2.0` when `s < 0`).
3. The `0–100` **risk index** (a heuristic severity index, **not** a probability) is `100 / (1 + exp(-0.85 * (z_eff - 3.5)))`, smoothed with EMA (`alpha = 0.25`).
4. `map_namur(risk_ema, baseline_state)` maps:
   - `C` (Check Function): `baseline_state == "collecting"`
   - `N` (Normal): `risk_ema < 35`
   - `M` (Maintenance Required): `35 <= risk_ema < 55` (or sensor fault)
   - `O` (Out of Specification): `55 <= risk_ema < 80`
   - `F` (Failure): `risk_ema >= 80`

### 2.2 Baseline Learning & Replay Results (Bearing `6206`)

- **Baseline learning (`N600.mat` + `N602.mat`, 398 packets):** `baseline_pct` progressed `0.3% → 50.0% → 100.0%` (`collecting → active`), fitting `PartIsolationForest` on `396` rolling windows (`133` features = 19 HUST channels × 7 rolling stats), with `healthy_score_median = -0.11053` and `healthy_score_iqr = 0.03757`.
- **Persistence rule (`k=3` of last `5` windows with `risk_raw >= 55`):**

| Phase (File) | Windows | `risk_ema` (min / med / max) | Persistence Alarms (`k=3, n=5`) | NAMUR Counts | Attribution Groups | Top Attributed Features |
|---|---:|---|---|---|---:|---|
| **Normal (`N604.mat`)** | 199 | `11.44 / 31.76 / 41.89` | `0` windows (`0` episodes) | `N: 142, M: 57` | `fft_band: 133`, `time_domain: 66` | `fft_band_4_10000-25600Hz` (133), `kurtosis` (52), `std` (14) |
| **Inner (`I604.mat`)** | 199 | `40.12 / 98.83 / 98.97` | `197` windows (`1` episode) | `M: 2, O: 2, F: 195` | `envelope: 199` | `env_band_1_100-300Hz` (159), `env_band_2_300-800Hz` (40) |
| **Outer (`O604.mat`)** | 199 | `88.24 / 90.39 / 99.16` | `197` windows (`1` episode) | `F: 199` | `fft_band: 159`, `envelope: 40` | `fft_band_4_10000-25600Hz` (159), `env_band_2_300-800Hz` (40) |
| **Ball (`B604.mat`)** | 148 | `91.81 / 99.42 / 99.54` | `146` windows (`1` episode) | `F: 148` | `envelope: 147`, `fft_band: 1` | `env_band_2_300-800Hz` (147), `fft_band_4_10000-25600Hz` (1) |

**Attribution check (un-tuned):**
- `inner` (`I604`) and `ball` (`B604`) shift overwhelmingly to **envelope** bands (`100–300 Hz` and `300–800 Hz`, `199/199` and `147/148` windows respectively).
- `outer` (`O604`) shifts primarily to **high-frequency FFT** (`10,000–25,600 Hz`, `159/199` windows) and secondarily to `env_band_2_300-800Hz` (`40/199` windows).
- Held-out `normal` (`N604`, 400 W) triggers **0 persistence alarms** (`risk_ema` median `31.76`), though `57/199` windows reach `M` (`35–41.89`) due to load shift (`400 W` vs `0 W + 200 W` training), attributed to `fft_band_4` and `kurtosis`.
