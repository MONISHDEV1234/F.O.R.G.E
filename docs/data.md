# F.O.R.G.E. v4.0 — Dataset Reference

> **Honesty policy:** Every claim in this file is sourced from either a published paper DOI,
> a direct measurement of the files, or confirmed arithmetic. Claims that could not be verified
> from docs are marked **[OBSERVATION]**. Synthetic data is always labelled as such.

---

## 1. HUST Bearing Dataset

| Field | Value |
|---|---|
| **Full name** | HUST bearing: a practical dataset for ball bearing fault diagnosis |
| **Paper** | Nguyen Thuan & Hoang Si Hong, *BMC Research Notes* (2023), DOI: [10.1186/s13104-023-06400-4](https://doi.org/10.1186/s13104-023-06400-4) |
| **Dataset DOI** | [10.17632/cbv7jyx4p9](https://doi.org/10.17632/cbv7jyx4p9) (Mendeley Data) |
| **University** | Hanoi University of Science and Technology (HUST) |
| **License** | CC BY 4.0 |
| **Nature** | **Real** lab accelerometer recordings of bearing faults — academic testbench, not factory |
| **Files** | 99 `.mat` files, ~665 MB raw |
| **Processed output** | `data/processed/hust_features.npz` (19 features per 0.1 s window) |

### 1.1 Sampling rate

**51,200 Hz, fixed for all files.**

Proof by arithmetic (confirmed from published spec):
- Standard files: 512,000 samples ÷ 51,200 Hz = **exactly 10.000 s**
- This matches the documented 10-second recording duration

> **Important:** Each `.mat` file contains a field named `fs` with values ranging 22–25 (in some unit).
> This field does **NOT** represent the vibration channel sampling rate — using `fs × 1000` as
> sampling rate gives durations of ~20 s, inconsistent with the 10 s documented spec.
> The `fs` field's meaning is **unknown** (not documented in the bundled files).
> It is stored in `file_registry['fs_field_stored']` for reference only.
> **All features are computed at 51,200 Hz.**

### 1.2 Filename convention

Confirmed by published spec and file-count arithmetic:

```
{fault_prefix}{bearing_code}{load_code}.mat

fault_prefix:  N  = normal (healthy)
               I  = inner race fault
               O  = outer race fault
               B  = ball fault
               IB = inner race + ball (compound)
               IO = inner race + outer race (compound)
               OB = outer race + ball (compound)

bearing_code:  4 = bearing 6204  (ID 20mm, OD 47mm, 8 balls × ⌀7.6mm)
               5 = bearing 6205  (ID 25mm, OD 52mm, 9 balls × ⌀7.8mm)
               6 = bearing 6206
               7 = bearing 6207
               8 = bearing 6208

load_code:     00 = 0 W motor load
               02 = 200 W motor load
               04 = 400 W motor load
```

**Example:** `I604.mat` = inner race fault, bearing 6206, 400 W load.

**Known omission:** Ball (`B`) and inner+ball (`IB`) faults are **not** tested on bearing 6204.
No `B4xx` or `IB4xx` files exist. File counts confirm this: N/I/O/IO/OB have 15 files each
(5 bearings × 3 loads), while B/IB have only 12 (bearings 6205–6208 × 3 loads).

### 1.3 `.mat` file contents

| Variable | Shape | Description |
|---|---|---|
| `data` | (N, 1) float64 | Vibration acceleration (g). **Used for all features.** |
| `fs` | (1, 1) float64 | Unknown unit, ~22–25. NOT the vibration sampling rate. |
| `rpm` | (N/2, 1) float64 | Shaft speed during recording. Present in some files only. **Never used as ML feature.** |
| `ru` | (N/2, 1) float64 | Secondary channel (possibly encoder). **[OBSERVATION]** |
| `ru_raw` | (350000, 1) float64 | Raw secondary channel. **[OBSERVATION]** |

### 1.4 Data quality issues & sample counts != 512,000

18 files do not have exactly 512,000 samples (measured directly from `data.shape[0]`):

| File | Samples | Duration @ 51,200 Hz | Windows (5,120 / hop 2,560) | Issue |
|---|---|---|---|---|
| `B602.mat` | 319,211 | 6.235 s | 123 | Truncated **and** corrupted `rpm` (mean ≈ −23.7M; `rpm` ignored) |
| `B604.mat` | 382,456 | 7.470 s | 148 | Truncated |
| `B800.mat` | 338,322 | 6.608 s | 131 | Truncated |
| `B802.mat` | 389,691 | 7.611 s | 151 | Truncated |
| `B804.mat` | 209,000 | 4.082 s | 80 | Truncated |
| `IB600.mat` | 562,001 | 10.977 s | 218 | **Longer recording** (+50,001 samples → +19 windows, explaining 11×199 + 218 = **2,407** `inner_ball` windows) |
| `IB602.mat`, `IB604.mat` | 512,001 | 10.000 s | 199 | +1 sample |
| `IO400.mat`, `IO402.mat`, `IO404.mat` | 512,001 | 10.000 s | 199 | +1 sample |
| `OB400.mat` | 465,242 | 9.087 s | 180 | Truncated |
| `OB402.mat` | 121,082 | 2.365 s | 46 | Heavily truncated |
| `OB404.mat` | 283,728 | 5.542 s | 109 | Truncated |
| `OB500.mat`, `OB502.mat`, `OB504.mat` | 512,001 | 10.000 s | 199 | +1 sample |
| `OB804.mat` | 256,000 | 5.000 s | 99 | Half-length |

Truncated and extended files are kept with their exact segment count and row slice recorded in `file_registry`.

### 1.5 Preprocessing

```
Script:  data_tools/preprocess_hust.py
Output:  data/processed/hust_features.npz

Windowing (chosen after empirical comparison against 0.5s and 1.0s in data_tools/compare_hust_features.py):
  Segment:  5,120 samples = 0.100 s at 51,200 Hz (exact)
  Hop:      2,560 samples (50% overlap)
  Result:   199 windows per standard 10-second file
  Note:     In compare_hust_features.py, longer windows (0.5s, 1.0s) yielded fewer
            training windows per file (~39 or ~19 vs 199), which confounded the
            Isolation Forest boundary; thus the worse 0.5s/1.0s FAR is confounded
            by training window count, not proof that longer windows are inherently worse.

Feature vector (19 features per window):
  Time-domain (7):
    rms, crest_factor, kurtosis, skewness, peak_to_peak, std, shape_factor
  FFT spectrum bands (5, Hz at 51,200 Hz, Nyquist = 25,600 Hz):
    fft_band_0:      0 –  1,000 Hz  (DC + sub-harmonic)
    fft_band_1:  1,000 –  3,000 Hz  (low freq)
    fft_band_2:  3,000 –  6,000 Hz  (mid freq)
    fft_band_3:  6,000 – 10,000 Hz  (high freq; bearing fault harmonics)
    fft_band_4: 10,000 – 25,600 Hz  (very high freq, up to Nyquist)
  Hilbert envelope-spectrum features (7, AC component of |hilbert(x)|):
    env_kurtosis, env_crest,
    env_band_0 (5–100 Hz), env_band_1 (100–300 Hz), env_band_2 (300–800 Hz),
    env_band_3 (800–2,000 Hz), env_band_4 (2,000–5,000 Hz)
```

### 1.6 Class counts (windows)

| Label | Fault prefix | Files | Windows |
|---|---|---|---|
| normal | N | 15 | 2,985 |
| inner | I | 15 | 2,985 |
| outer | O | 15 | 2,985 |
| ball | B | 12 | 2,026 |
| inner_ball | IB | 12 | 2,407 |
| inner_outer | IO | 15 | 2,985 |
| outer_ball | OB | 15 | 2,623 |
| **TOTAL** | | **99** | **18,996** |

`ball` and `outer_ball` are lower due to truncated files (`B602–B804`, `OB400–OB404`, `OB804`) and `ball` omitting 6204; `inner_ball` is 2,407 (> 12×199 = 2,388) because `IB600.mat` has 562,001 samples (218 windows).

### 1.7 Train / test splits

**Rule: splits are strictly by FILE, never by window.**

1. **PRIMARY (per-machine baseline — matches F.O.R.G.E. product):**
   - For each bearing model separately (`6204`–`6208`), train on `normal` files at loads `00` (0 W) and `02` (200 W), and test on held-out `normal` at load `04` (400 W) plus **all** fault files of that same bearing model.
2. **SECONDARY (cross-bearing stress test):**
   - Train on `normal` files of bearings `6204` + `6205` (`N400–N504`, 6 files).
   - Test on held-out `normal` files of bearings `6206`–`6208` (9 files) plus all fault files (84 files).

**Anti-leakage guarantee:**
Tests (`TestTrainTestSplit` in `backend/tests/test_data_tools.py`) assert zero file overlap and zero window overlap for both protocols.

---

## 2. AI4I 2020 Predictive Maintenance Dataset

| Field | Value |
|---|---|
| **Full name** | AI4I 2020 Predictive Maintenance Dataset |
| **Source** | UCI ML Repository, ID 601 |
| **URL** | https://archive.ics.uci.edu/ml/machine-learning-databases/00601/ai4i2020.csv |
| **License** | CC BY 4.0 |
| **Nature** | ⚠️ **PUBLISHED SYNTHETIC DATASET** — generated by simulation, NOT real factory data |
| **Size** | 510 KB, 10,000 rows × 14 columns |
| **Processed output** | `data/processed/ai4i_features.npz`, ~150 KB |

### 2.1 Why "published synthetic"

The dataset description on the UCI page states it was *synthetically generated* to reflect
real predictive maintenance scenarios. It is widely cited in the literature as a benchmark
but does **not** represent actual sensor readings from a physical machine.

**You must describe this dataset as "published synthetic benchmark" in all docs, slides, and UI.**
Never call it "real factory data", "production data", or omit the synthetic qualifier.

### 2.2 Columns used

| Column | Used for |
|---|---|
| Air temperature [K] | Feature |
| Process temperature [K] | Feature |
| Rotational speed [rpm] | Feature |
| Torque [Nm] | Feature |
| Tool wear [min] | Feature |
| Machine failure | Label (evaluation only, **never training**) |
| TWF, HDF, PWF, OSF, RNF | Failure sub-type labels (evaluation only) |

### 2.3 Class distribution

| Class | Count | % |
|---|---|---|
| Healthy (failure = 0) | 9,661 | 96.6% |
| Failure (failure = 1) | 339 | 3.4% |

Failure sub-types: TWF=46, HDF=115, PWF=95, OSF=98, **RNF=19**

**Note on RNF (Random Failure):** RNF events are random failures with no physical cause
encoded in the features. They cannot be predicted from the 5 input features.
In evaluation, RNF samples are included but their presence artificially lowers precision —
this is documented and not corrected by cherry-picking.

### 2.4 No time axis

AI4I has no timestamp column. The replay connector assigns synthetic timestamps starting
from `time.time()` at the configured `--hz` rate. All replayed packets are tagged
`device_id = "replay_ai4i"` so the ingest layer can identify the source.

**Do not use AI4I for:**
- Time-series forecasting (no Δt between samples)
- Jitter analysis (timestamps are synthetic)
- Any claim involving sensor timing

**Do use AI4I for:**
- Validating detection logic on a published benchmark
- Reporting detection rate on a known synthetic distribution

### 2.5 Preprocessing

```
Script:  data_tools/preprocess_ai4i.py
Output:  data/processed/ai4i_features.npz  (~150 KB)

No windowing — each row is one sample.
Features: 5 continuous columns (see §2.2).
Labels used for evaluation only; training uses X_healthy only (unsupervised).
```

---

## 2b. MaFaulDa (Machinery Fault Database, UFRJ)

| Field | Value |
|---|---|
| **Full name** | MAFAULDA — Machinery Fault Database |
| **Source URL** | [https://www02.smt.ufrj.br/~offshore/mfs/page_01.html](https://www02.smt.ufrj.br/~offshore/mfs/page_01.html) |
| **Authors / Lab** | Signals, Multimedia, and Telecommunications Lab (SMT), COPPE/Poli/UFRJ (contact: Felipe M. L. Ribeiro, `felipe.ribeiro@smt.ufrj.br`) |
| **License / Terms** | **No license stated on source page.** Publicly hosted academic database; raw files are **not** redistributed. |
| **Nature** | **Real** lab accelerometer recordings from a SpectraQuest ABVT Machinery Fault Simulator |
| **Sampling rate & duration** | `50,000 Hz`, `5 s` per CSV sequence (`250,000` samples/channel), 8 columns (`tachometer`, 3× underhang accel, 3× overhang accel, `microphone`) |
| **Channel used** | Column 2 (`underhang_radial` accelerometer) |
| **Subset downloaded** | **Only** `normal` (**49** CSVs), `imbalance` (**333** CSVs), and `horizontal-misalignment` (**197** CSVs). Does **not** cover bearing faults (underhang/overhang) or vertical misalignment. |
| **Processed output** | `data/processed/mafaulda_features.npz` (`1,873,833` bytes / `1.79 MB`, gitignored; `49/49` normal + seeded random `24/333` imbalance + `24/197` horizontal_misalignment, `seed=42`; `base_19` + `sync_30` features per 5,000-sample window, 50% overlap, file-level splits) |

### Local Archive Sizes & SHA-256 Checksums (`data/raw/mafaulda/`, `3.6 GB` total, gitignored)
- `normal.zip`: `325,307,137` bytes · **49** CSVs · SHA-256 `e275cb48c23046a89b5971e8b802e7ff06f26e8a70d46973a231cc5fc56c2fce`
- `imbalance.zip`: `2,212,894,986` bytes · **333** CSVs · SHA-256 `0e4217a49377615f020a599945b63c1e45c1611c32a3d47bcfadd7e45d808438`
- `horizontal-misalignment.zip`: `1,306,244,927` bytes · **197** CSVs · SHA-256 `2ef4655fe17b3a8d41208a834d3c6a9084862ed155ec59a1c8f3785329bc970e`
- `data/processed/mafaulda_features.npz`: `1,873,833` bytes · SHA-256 `3f732ade39478dd930f5a3841dfc3190698fc3bfb14ba5c8687d2540517cc75a` *(superseded earlier `743,121`-byte `19`-feature file `a791a180...`)*

---

## 3. Git hygiene

```
data/raw/       ← gitignored — never committed (665 MB HUST + AI4I CSV)
data/processed/ ← committed — small .npz files only (810 KB + 150 KB)
```

Verified by `git ls-files | grep -i ".mat"` → empty output.
Covered by `.gitignore` line 19: `data/raw/`.
Test `TestGitHygiene::test_no_mat_files_staged_or_tracked` asserts this permanently.

---

## 4. Citing these datasets

If slides or docs reference this data:

```
HUST Bearing Dataset:
  "Real lab bearing-fault recordings. HUST Bearing Dataset,
   Mendeley Data, DOI: 10.17632/cbv7jyx4p9, CC BY 4.0."

AI4I 2020:
  "Published synthetic benchmark dataset. UCI ML Repository ID 601,
   CC BY 4.0. NOT real factory data."
```
