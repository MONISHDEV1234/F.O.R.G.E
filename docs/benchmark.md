# F.O.R.G.E. v4.0 — Benchmark & Evaluation Report

> **Policy:** Every number in this document comes directly from a runnable script in this repository.
> Recall is always reported alongside false-alarm rate (FAR) and class prevalence, with 95%
> bootstrap confidence intervals computed over **files** (not windows). Held-out normal durations
> (`50.0 s`–`150.0 s`) are too short to extrapolate an hourly false-alarm rate, so event-level
> false alarms are reported as raw episode counts over exact normal seconds.

---

## 1. HUST Bearing Dataset Evaluation

**Reproduce command (run from repo root with `backend/venv` activated):**
```bash
python -m data_tools.evaluate_hust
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

**"File detected" definition:** A fault file is counted as detected if at least one `k = 3` of `n = 5` persistence episode triggers anywhere in the file.

#### Headline Results — Pooled Primary (All 3 Rotations Combined)
- **Test set size:** `15` normal files (`2,985` windows, `150.0 s` total normal data) + `84` fault files (`16,011` windows); **fault prevalence = `84.3%`** (`16,011 / 18,996`).
- **AUROC:** `0.9663` (`95%` file-bootstrap CI: `[0.9125, 0.9978]`)
- **Window FAR (normal):** `7.10%` (`95%` CI: `[0.84%, 15.58%]`)
- **Event false alarms (`k=3, n=5`):** `27` false episodes in `150.0 s` of held-out normal data *(note: `150.0 s` total is too small to estimate an hourly rate)*.
- **Overall Fault Recall (window):** `93.37%` (`95%` CI: `[88.69%, 97.39%]`)
- **Fault Files Detected (`k=3, n=5`):** `82 / 84` — **2 missed fault files:** `O602.mat` (`outer`, Rotation 3, `1.01%` window recall, `0` episodes) and `O802.mat` (`outer`, Rotation 3, `3.52%` window recall, `0` episodes).

> **Condition-dependence & limitations:**
> - **Detection is condition-dependent:** In Rotation 2 (`train N@02 → test @00`), window FAR rises to `18.39%` (`25` false episodes in `50.0 s`), and held-out normal data across all 3 rotations is only `150.0 s` in total.
> - **Attribution is not a fault-type classifier:** Z-score attribution reports which features deviate most from the healthy baseline; it does not classify fault types.
> - **Known limitations:** Weak outer-race recall (`O602.mat`, `O802.mat`, `O800.mat`), poor cross-bearing threshold transfer (`38.27%` FAR in Protocol 2), and sensitivity to baseline load coverage (`N604.mat` produced `57` NAMUR `M` windows when trained on `0 W + 200 W`).

| Rotation | Train (`normal`) | Val (`normal + faults`) | Test (`normal + faults`) | Val Selected `(q, k, n)` |
|---|---|---|---|---|
| **1** | `00` (5f, 995w) | `02` (5f+28f) | `04` (5f/995w/`50.0 s` + 28f/5,212w) | `p99` (`0.18205`), `k=3, n=5` |
| **2** | `02` (5f, 995w) | `04` (5f+28f) | `00` (5f/995w/`50.0 s` + 28f/5,504w) | `p99` (`0.21816`), `k=3, n=5` |
| **3** | `04` (5f, 995w) | `00` (5f+28f) | `02` (5f/995w/`50.0 s` + 28f/5,295w) | `p90` (`0.21825`), `k=3, n=5` |

#### Per-Rotation Held-Out Test Results (Alongside Pooled Primary)

| Rotation | Prevalence (fault) | AUROC `[95% CI]` | Window FAR `[95% CI]` | Event False Alarms (`k=3, n=5`) | Fault Recall `[95% CI]` | Files Detected | Weakest Class |
|---|---|---|---|---|---|---|---|
| **1 (`@04`)** | `84.0%` (`5,212/6,207`) | `0.9969` `[0.9894, 1.0000]` | `2.41%` `[0.00%, 7.24%]` | `2` episodes in `50.0 s` | `99.50%` `[98.67%, 100.00%]` | `28/28` | `outer` (`97.69%`) |
| **2 (`@00`)** | `84.7%` (`5,504/6,499`) | `0.9360` `[0.8234, 0.9972]` | `18.39%` `[1.61%, 39.51%]` | `25` episodes in `50.0 s` | `93.90%` `[85.84%, 99.84%]` | `28/28` | `outer` (`81.91%`) |
| **3 (`@02`)** | `84.2%` (`5,295/6,290`) | `0.9983` `[0.9960, 1.0000]` | `0.50%` `[0.00%, 1.11%]` | `0` episodes in `50.0 s` | `86.78%` `[76.78%, 95.94%]` | `26/28` | `outer` (`60.90%`) |
| **Pooled** | `84.3%` (`16,011/18,996`) | `0.9663` `[0.9125, 0.9978]` | `7.10%` `[0.84%, 15.58%]` | `27` episodes in `150.0 s` | `93.37%` `[88.69%, 97.39%]` | `82/84` | `outer` (`80.17%`) |

#### Pooled Per-Class Recall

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

**Reproduce command (run from repo root with `backend/venv` activated):**
```bash
python -m data_tools.compare_hust_features
```

Adding the 7 Hilbert envelope-spectrum features to `0.1 s` (`5,120` samples) improves Primary AUROC (`0.9920 → 0.9986`) and Secondary fault recall (`88.85% → 99.47%`). Note that the worse FAR observed at `0.5 s` and `1.0 s` in that script is **confounded by the reduced number of training windows per file** (~39 or ~19 vs 199), not proof that longer windows are inherently worse.

---

## 2. End-to-End Phase 3 Pipeline Proof (Real HUST Replay via `/api/ingest`)

**Reproduce command (run from repo root with `backend/venv` activated):**
```bash
python -m data_tools.replay_hust_e2e
```

**Saved outputs:**
- Per-window trace (745 rows): `docs/hust_replay_trace.csv`
- Summary JSON: `docs/hust_replay_summary.json`

### 2.1 How NAMUR Thresholds Are Derived from the Training Distribution

In `backend/app/ml/isolation_forest.py` (`PartIsolationForest._calibrate_risk`) and `backend/app/ml/namur.py` (`map_namur`):
1. During `collecting`, `PartIsolationForest.fit(X_healthy)` computes the Isolation Forest anomaly score `s = -decision_function(X_scaled)` across all healthy training windows and stores `healthy_median = median(s)` and `healthy_iqr = max(p75(s) - p25(s), 0.02)`.
2. Incoming windows are normalized relative to the healthy training distribution via `z_if = (s - healthy_median) / max(healthy_iqr, 0.05)` (combined with bounded RMS Z-score `rms_z` if `rms_z > 2.8`, and capped at `z_eff <= 2.0` when `s < 0`).
3. The `0–100` **risk index** (a heuristic severity index, **not** a probability) is `100 / (1 + exp(-0.85 * (z_eff - 3.5)))`, smoothed with EMA (`alpha = 0.25`).
4. `map_namur(risk_ema, baseline_state)` in `backend/app/ml/namur.py` applies **fixed cutoffs on a risk index calibrated from the training distribution** (`healthy_median` and `healthy_iqr`):
   - `C` (Check Function): `baseline_state == "collecting"`
   - `N` (Normal): `risk_ema < 35` (`z_eff < ~2.77` IQRs above `healthy_median`)
   - `M` (Maintenance Required): `35 <= risk_ema < 55` (`~2.77–3.74` IQRs above `healthy_median`, or sensor fault)
   - `O` (Out of Specification): `55 <= risk_ema < 80` (`~3.74–5.13` IQRs above `healthy_median`)
   - `F` (Failure): `risk_ema >= 80` (`>= ~5.13` IQRs above `healthy_median`)

### 2.2 Baseline Learning & Replay Results (Bearing `6206`, 19-Feature Direct Model)

- **Baseline learning (`N600.mat` + `N602.mat`, 398 packets):** `baseline_pct` progressed `0.3% → 50.0% → 100.0%` (`collecting → active`), fitting `PartIsolationForest` directly on `398` windows (`19` HUST features — exact match to the benchmarked model; no 7-stat rolling expansion), with `healthy_score_median = -0.10295` and `healthy_score_iqr = 0.04114`.
- **Persistence rule (`k=3` of last `5` windows with `risk_raw >= 55`):**

| Phase (File) | Windows | `risk_ema` (min / med / max) | Persistence Alarms (`k=3, n=5`) | NAMUR Counts | Attribution Groups | Top Attributed Features |
|---|---:|---|---|---|---:|---|
| **Normal (`N604.mat`)** | 199 | `11.09 / 18.47 / 43.30` | `0` windows (`0` episodes) | `N: 195, M: 4` | `fft_band: 155`, `time_domain: 23`, `envelope: 21` | `fft_band_4_10000-25600Hz` (135), `fft_band_3_6000-10000Hz` (19), `skewness` (15) |
| **Inner (`I604.mat`)** | 199 | `39.23 / 99.55 / 99.58` | `197` windows (`1` episode) | `M: 2, O: 2, F: 195` | `envelope: 199` | `env_band_1_100-300Hz` (139), `env_band_2_300-800Hz` (60) |
| **Outer (`O604.mat`)** | 199 | `94.98 / 96.16 / 98.65` | `197` windows (`1` episode) | `F: 199` | `fft_band: 199` | `fft_band_4_10000-25600Hz` (199) |
| **Ball (`B604.mat`)** | 148 | `97.05 / 99.61 / 99.67` | `146` windows (`1` episode) | `F: 148` | `envelope: 120`, `fft_band: 28` | `env_band_2_300-800Hz` (119), `fft_band_4_10000-25600Hz` (28), `env_band_4_2000-5000Hz` (1) |

**Attribution check (un-tuned):**
- `inner` (`I604`) and `ball` (`B604`) shift primarily to **envelope** bands (`199/199` and `120/148` windows respectively).
- `outer` (`O604`) shifts `199/199` windows to **high-frequency FFT** (`fft_band_4_10000-25600Hz`).
- Held-out `normal` (`N604`, 400 W) stays `N` for `195/199` windows (`risk_ema` median `18.47`, `0` persistence alarms), with `4/199` windows reaching `M` (max `43.30`) and `135/199` windows attributed to `fft_band_4_10000-25600Hz` due to the `400 W` load shift.

---

## 3. Diagnostic Findings: Pipeline Comparison, Load Coverage, Missed Outer Files & Attribution Sanity

**Reproduce command (run from repo root with `backend/venv` activated):**
```bash
python -m data_tools.diagnose_hust_caveats
```

### 3.1 Product 133-Feature Rolling Pipeline vs 19-Feature Benchmark
The live `/api/ingest` pipeline computes 7 rolling statistics (`TimeRollingBuffer(2.0s)`) over each incoming channel (`19 × 7 = 133` features for HUST replay). Benchmarking the exact 133-feature pipeline on the same 3-load rotation (`p99` val-calibrated, `k=3, n=5`):
- **Pooled 133-feature (`84.3%` prevalence):** AUROC = `0.9625` (`95%` CI: `[0.9191, 0.9928]`), Window FAR = `3.89%` (`7` episodes in `150.0 s`), **Fault Recall = `58.80%`** (`Rot 1: 93.85%`, `Rot 2: 69.51%`, `Rot 3: 13.17%`).
- **Decision:** Switched the HUST product path (`data_source == "hust_bearing"`) to the **19-feature per-window model** so product and benchmark match. The 7-statistic rolling expansion (`133` features) is retained **only** for multi-sensor simulated `cnc_mill` streams and is **experimental, unbenchmarked** (no real `cnc_mill` dataset exists).

### 3.2 Protocol 3 — Baseline Load Coverage (Train on 2 Loads, Test on 3rd, 19-Feature Pipeline)
Using `PartIsolationForest` on the **19-feature** pipeline when training on **2 loads** instead of 1:

| Train Loads → Test Load | Prevalence | AUROC `[95% CI]` | Normal NAMUR `M` `[95% CI]` | Normal FAR (`O/F`) `[95% CI]` | Fault Recall (`O/F`) `[95% CI]` |
|---|---:|---|---|---|---|
| `02, 04 → 00` | `84.7%` | `0.9025` `[0.7110, 0.9985]` | `16.18%` `[2.91%, 29.75%]` | `26.03%` `[5.33%, 54.87%]` | `100.00%` `[100.00%, 100.00%]` |
| `00, 04 → 02` | `84.2%` | `0.9998` `[0.9993, 1.0000]` | `0.80%` `[0.00%, 2.21%]` | `0.50%` `[0.00%, 1.31%]` | `100.00%` `[100.00%, 100.00%]` |
| `00, 02 → 04` | `84.0%` | `0.9995` `[0.9982, 1.0000]` | `1.81%` `[0.20%, 3.82%]` | `4.02%` `[0.70%, 7.45%]` | `100.00%` `[100.00%, 100.00%]` |
| **Pooled 2-Load** | `84.3%` | `0.9628` `[0.8910, 0.9994]` | `6.26%` `[1.51%, 13.17%]` | `10.18%` `[2.34%, 21.41%]` | `100.00%` `[100.00%, 100.00%]` |

> **Note:** Protocol 3 pooled recall of `100.00%` with `10.18%` normal FAR (`O/F`) is **not** evidence of good detection — it reflects the high `26.03%` FAR when `00` (0 W) is held out after training only on loaded runs (`02 + 04`). Training on `00 + 02` drops held-out `04` normal NAMUR `M` rate to `1.81%` and `O/F` FAR to `4.02%`.

### 3.3 Missed Outer Files Investigation (`O602`, `O802`, `O800`)
Measured feature means show these files do **not** have weak fault amplitudes:
- `O602.mat` (`rms=0.4613`, `fft_band_4=0.0438`, `env_band_2=0.0051`) is stronger than `N604.mat` (`rms=0.1497`, `fft_band_4=0.0025`, `env_band_2=0.0004`) and comparable to `O604.mat` (`rms=0.4530`, detected at `88.94%`).
- `O802.mat` (`rms=0.6889`, `fft_band_4=0.1507`) and `O800.mat` (`rms=0.6874`, `fft_band_4=0.1513`) are ~2.5× higher in RMS and ~11× higher in `fft_band_4` than `N800–N804` (`rms=0.250–0.280`).
- **Hypothesis (unverified):** In Rotations 2 & 3, single-load training (`N@02` or `N@04`) paired with higher-variance `N@00` validation raised the calibrated threshold (`0.218`) above the Isolation Forest scores of `O602`/`O802`/`O800`.

### 3.4 Attribution Sanity Check (BPFO, BPFI, BSF vs Observed Attribution)
Using documented HUST bearing geometry (`docs/data.md`, `1,500 RPM` = `25.0 Hz` shaft speed, `alpha = 0°`):
- **6204:** `BPFO = 77.31 Hz`, `BPFI = 122.69 Hz`, `BSF = 52.26 Hz`
- **6205:** `BPFO = 89.71 Hz`, `BPFI = 135.29 Hz`, `BSF = 59.17 Hz`
- **6206:** `BPFO = 89.21 Hz`, `BPFI = 135.79 Hz`, `BSF = 57.78 Hz`
- **6207:** `BPFO = 89.13 Hz`, `BPFI = 135.87 Hz`, `BSF = 57.59 Hz`
- **6208:** `BPFO = 90.18 Hz`, `BPFI = 134.82 Hz`, `BSF = 60.51 Hz`

**Sanity check against `ENV_BANDS_HZ` and `hust_replay_summary.json`:**
- `inner` (`I604`): attributed `159/199` to `env_band_1 (100–300 Hz)` — **contains** `BPFI = 135.79 Hz` (`40/199` in `env_band_2` harmonics).
- `ball` (`B604`): attributed `147/148` to `env_band_2 (300–800 Hz)` (harmonics) — **does not** hit `env_band_0 (5–100 Hz)` where fundamental `BSF = 57.78 Hz` lies.
- `outer` (`O604`): attributed `159/199` to `fft_band_4 (10,000–25,600 Hz)` and `40/199` to `env_band_2 (300–800 Hz)` — **does not** hit `env_band_0` (`BPFO = 89.21 Hz`).
- **Load sensitivity of `fft_band_4`:** In held-out normal `N604.mat` (`400 W`), `133/199` windows were also attributed to `fft_band_4_10000-25600Hz`, confirming that `fft_band_4` responds to normal load increases as well as outer-race faults.


---

## 5. MaFaulDa Rotating-Machinery Benchmark (Side-by-Side: `base_19` vs `sync_30`)

**Reproduce command (run from repo root with `backend/venv` activated, requires local `data/processed/mafaulda_features.npz`):**
```bash
python -m data_tools.benchmark_mafaulda
```

- **Tachometer verification:** Rising-edge midpoint detection with `5 ms` debounce on column `0` succeeded on all `85/85` processed files (`tach_failures = 0`).
- **Feature sets compared:**
  - `base_19`: original 19 bearing-oriented features (`0.100 s` window at `50,000 Hz`, col 2 `underhang_radial`).
  - `sync_30`: `base_19` + 11 shaft-synchronous & `<500 Hz` features (`1x/2x/3x` underhang, `1x/2x` overhang, `1x` cross-location phase `cos/sin`, and 4 bands `<500 Hz` from a `0.500 s` Hann context).

| Protocol & Feature Set | Prevalence | Val `(q, k, n)` | AUROC `[95% CI]` | Window FAR `[95% CI]` | Normal Episodes | Fault Recall `[95% CI]` | `imbalance` Recall | `horizontal_misalignment` Recall |
|---|---|---|---|---|---|---|---|---|
| **P1 Disjoint Speeds (`base_19`)** | `58.5%` | `p99, k=3, n=5` | `0.4616` `[0.3168, 0.6110]` | `4.28%` `[2.08%, 6.71%]` | `8` in `85.0 s` | `19.91%` `[11.78%, 29.04%]` (`13/24`) | `31.73%` `[22.14%, 41.75%]` | `8.08%` `[0.34%, 20.88%]` |
| **P1 Disjoint Speeds (`sync_30`)** | `58.5%` | `p99, k=5, n=8` | `0.3426` `[0.2124, 0.4737]` | `1.72%` `[0.42%, 3.45%]` | `1` in `85.0 s` | `5.13%` `[1.73%, 9.22%]` (`0/24`) | `10.10%` `[4.04%, 17.17%]` | `0.17%` `[0.00%, 0.42%]` |
| **P2 Interleaved (`base_19`)** | `60.0%` | `p90, k=2, n=3` | `0.8555` `[0.7440, 0.9430]` | `18.75%` `[7.20%, 33.15%]` | `50` in `80.0 s` | `69.78%` `[55.05%, 84.14%]` (`23/24`) | `78.96%` `[58.42%, 96.97%]` | `60.61%` `[37.29%, 82.67%]` |
| **P2 Interleaved (`sync_30`)** | `60.0%` | `p99, k=5, n=8` | `0.8845` `[0.7778, 0.9624]` | `5.11%` `[0.00%, 13.57%]` | `6` in `80.0 s` | `37.46%` `[20.36%, 55.94%]` (`10/24`) | `60.69%` `[33.33%, 85.69%]` | `14.23%` `[1.18%, 33.84%]` |

> **Honest conclusions:**
> 1. **Speed extrapolation fails (Protocol 1):** Both `base_19` (`AUROC 0.4616`) and `sync_30` (`AUROC 0.3426`) perform below chance when trained on low speeds and tested on unseen higher speeds.
> 2. **No proven improvement from `sync_30` (Protocol 2):** AUROC CIs overlap (`[0.7440, 0.9430]` vs `[0.7778, 0.9624]`). Under `p99` calibration, `sync_30` reduces FAR (`5.11%` vs `18.75%`) but drops `horizontal_misalignment` recall to **`14.23%`** (`[1.18%, 33.84%]`).
> 3. **Bearing-oriented baseline:** The 19-feature set was designed for bearings, and adding shaft-synchronous features to an unsupervised `IsolationForest` does not resolve misalignment or cross-speed generalization.
