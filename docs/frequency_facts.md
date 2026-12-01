# F.O.R.G.E. v4.0 — Frequency & Bearing Fault Reference

> **Policy:** Every constant below cites its exact file and line number. Assumptions (such as nominal `1,500 RPM` and $\alpha = 0^\circ$ contact angle) are explicitly marked.

---

## 1. Dataset Sampling Rates & Windowing

| Parameter | HUST Bearing | MaFaulDa (UFRJ) | Code Reference |
|---|---|---|---|
| **Sampling rate ($f_s$)** | `51,200 Hz` | `50,000 Hz` (`50 kHz`) | `data_tools/preprocess_hust.py:67`, `data_tools/preprocess_mafaulda.py:30` |
| **Arithmetic / source check** | `512,000 samples ÷ 51,200 Hz = 10.000 s` (`docs/data.md:27–28`) | `250,000 samples ÷ 50,000 Hz = 5.000 s`; [UFRJ source page](https://www02.smt.ufrj.br/~offshore/mfs/page_01.html) | `docs/data.md:24–28`, `data_tools/preprocess_mafaulda.py:4–6` |
| **`.mat` `fs` field** | Per the HUST paper (`10.1186/s13104-023-06400-4`), `fs` is the **shaft rotational frequency (Hz)** (`load=00`: med `24.83 Hz` / `1,490 RPM`; `load=02`: med `24.16 Hz` / `1,450 RPM`; `load=04`: med `22.88 Hz` / `1,373 RPM`), **not** the vibration sampling rate (`51,200 Hz`) | N/A (CSV files) | `data_tools/preprocess_hust.py:161` |
| **Window length** | `5,120` samples (`0.100 s`) | `5,000` samples (`0.100 s`) *(+ `25,000` / `0.500 s` sync context)* | `preprocess_hust.py:68`, `preprocess_mafaulda.py:31, 33` |
| **Overlap / hop** | `50%` (`hop = 2,560` samples = `0.050 s`) | `50%` (`HOP_SAMPLES = 2,500` = `0.050 s`) | `preprocess_hust.py:69, 174`, `preprocess_mafaulda.py:32` |
| **FFT resolution ($\Delta f = f_s / N$)** | `51,200 / 5,120 = 10.0 Hz/bin` | `50,000 / 5,000 = 10.0 Hz/bin` (`2.0 Hz/bin` for `0.5 s` sync context) | `preprocess_hust.py:129`, `preprocess_mafaulda.py:33` |
| **Nyquist frequency ($f_s / 2$)** | `25,600 Hz` | `25,000 Hz` | `preprocess_hust.py:76`, `preprocess_mafaulda.py:42` |

### Band Edges (Hz)
- **HUST `FFT_BANDS_HZ`** (`data_tools/preprocess_hust.py:71–77`): `[0, 1,000)`, `[1,000, 3,000)`, `[3,000, 6,000)`, `[6,000, 10,000)`, `[10,000, 25,600)` Hz.
- **HUST `ENV_BANDS_HZ`** (`data_tools/preprocess_hust.py:79–85`): `[5, 100)`, `[100, 300)`, `[300, 800)`, `[800, 2,000)`, `[2,000, 5,000)` Hz.
- **MaFaulDa `FFT_BANDS_HZ`** (`data_tools/preprocess_mafaulda.py:37–43`): `[0, 1,000)`, `[1,000, 3,000)`, `[3,000, 6,000)`, `[6,000, 10,000)`, `[10,000, 25,000)` Hz.
- **MaFaulDa `ENV_BANDS_HZ`** (`data_tools/preprocess_mafaulda.py:45–51`): `[5, 100)`, `[100, 300)`, `[300, 800)`, `[800, 2,000)`, `[2,000, 5,000)` Hz.
- **MaFaulDa `LOW_BANDS_HZ`** (`data_tools/preprocess_mafaulda.py:53–58`): `[5, 30)`, `[30, 100)`, `[100, 250)`, `[250, 500)` Hz.

### Replay Update Rate vs Sampling Rate & UI Update Rate
- **HUST replay worker (`backend/app/api/stream.py:223, 240`):** advances `_replay_ts += 0.05` (`20` windows/s logical rate) and sleeps `time.sleep(0.025)` (`~40` windows/s wall-clock replay pacing, ~2× real-time).
- **MaFaulDa replay worker (`backend/app/api/stream.py:285, 309`):** advances `_replay_ts += 0.05` and sleeps `time.sleep(0.03)` (`~33.3` windows/s wall-clock pacing).
- **UI update rate:** Configured by `STREAM_HZ = 10` (`backend/app/core/config.py:34`), the viewer receives **10 SSE updates/second (`10 Hz`)** of precomputed feature-window telemetry — not raw `51,200 Hz` / `50,000 Hz` accelerometer samples *(measured `sse_rate` in `scripts/preflight.sh` is `TODO` outside the sandbox)*.

---

## 2. HUST Shaft Speeds & Bearing Fault Frequencies

### Paper Passage & Measured `.mat` `rpm` / `fs` Comparison
- **Paper source:** Nguyen Duc Thuan & Hoang Si Hong, *"HUST bearing: a practical dataset for ball bearing fault diagnosis"*, *BMC Research Notes* (2023), DOI [10.1186/s13104-023-06400-4](https://bmcresnotes.biomedcentral.com/articles/10.1186/s13104-023-06400-4).
  - Data description definitions in the paper: **`data`** = recorded raw vibration signal (`51,200 Hz`, `10 s`); **`fs`** = shaft rotational frequency in **Hz**; **`rpm`** = shaft angular velocity in **RPM during the run-up time**; **`ru` / `ru_raw`** = run-up vibration signals. No single fixed nominal RPM is enforced across loads because the powder brake (`0 W`, `200 W`, `400 W`) induces motor slip.
- **Measured `.mat` `fs` (steady-state shaft frequency across all 99 files):**
  - `load=00` (`0 W`, `n=33`): `min=24.73 Hz` (`1,484 RPM`), `med=24.83 Hz` (`1,490 RPM`), `max=24.96 Hz` (`1,498 RPM`) — within `<1%` of `1,500 RPM`.
  - `load=02` (`200 W`, `n=33`): `min=22.89 Hz` (`1,373 RPM`), `med=24.16 Hz` (`1,450 RPM`), `max=24.42 Hz` (`1,465 RPM`).
  - `load=04` (`400 W`, `n=33`): `min=22.53 Hz` (`1,352 RPM`), `med=22.88 Hz` (`1,373 RPM`), `max=23.24 Hz` (`1,394 RPM`) — `1,500 RPM` overestimates this by **`~9.3%` (`~127 RPM`)**.
- **Measured `.mat` `rpm` channel (run-up time, excluding corrupted `B602.mat`):**
  - `53 / 98` files have missing or non-finite `rpm`. Across the `45` valid files, `overall median-of-medians = 740.2 RPM` (`12.34 Hz`, `min=0.0`, `max=1,491.6 RPM`) because `rpm` records the motor ramp-up from `0` to steady-state speed (`~1,350–1,492 RPM`), **not** steady-state speed.
- **Geometry source:** HUST paper (`10.1186/s13104-023-06400-4`), `docs/data.md:52–56`, and `data_tools/diagnose_hust_caveats.py:224–236`. Contact angle $\alpha = 0^\circ$ is **assumed** for deep-groove ball bearings.

**Standard formulas:**
$$\text{BPFO} = \frac{N_b}{2} f_r \left(1 - \frac{d}{D}\cos\alpha\right), \quad \text{BPFI} = \frac{N_b}{2} f_r \left(1 + \frac{d}{D}\cos\alpha\right)$$
$$\text{BSF} = \frac{D}{2d} f_r \left(1 - \left(\frac{d}{D}\cos\alpha\right)^2\right), \quad \text{FTF} = \frac{1}{2} f_r \left(1 - \frac{d}{D}\cos\alpha\right)$$

#### Speed A: `1,500 RPM` (`25.00 Hz`) — **ASSUMED nominal (`~0 W` unloaded)** vs Speed B: `1,373 RPM` (`22.88 Hz`) — **VERIFIED `400 W` `.mat` `fs` median**

| Bearing | $N_b$ | $d$ / $D$ (mm) | $\alpha$ (assumed) | BPFO (`25.0` / `22.88 Hz`) | BPFI (`25.0` / `22.88 Hz`) | BSF (`25.0` / `22.88 Hz`) | FTF (`25.0` / `22.88 Hz`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **6204** | 8 | 7.600 / 33.5 | `0°` | `77.31` / `70.76` | `122.69` / `112.28` | `52.26` / `47.83` | `9.66` / `8.84` |
| **6205** | 9 | 7.800 / 38.5 | `0°` | `89.71` / `82.10` | `135.29` / `123.82` | `59.17` / `54.15` | `9.97` / `9.12` |
| **6206** | 9 | 9.525 / 46.0 | `0°` | `89.21` / `81.64` | `135.79` / `124.28` | `57.78` / `52.88` | `9.91` / `9.07` |
| **6207** | 9 | 11.112 / 53.5 | `0°` | `89.13` / `81.58` | `135.87` / `124.34` | `57.59` / `52.70` | `9.90` / `9.06` |
| **6208** | 9 | 11.906 / 60.0 | `0°` | `90.18` / `82.53` | `134.82` / `123.39` | `60.51` / `55.38` | `10.02` / `9.17` |

*(For comparison, at the `740.2 RPM` / `12.34 Hz` run-up `rpm` channel median, 6206 gives `BPFO=44.02 Hz`, `BPFI=67.01 Hz`, `BSF=28.51 Hz`, `FTF=4.89 Hz` — all three shift into `env_band_0`.)*

**Frequency resolution note ($\Delta f = 10.0\text{ Hz/bin}$):** At `10.0 Hz/bin`, `BPFO` (`81.6–90.2 Hz`), `BPFI` (`123.4–135.9 Hz`), and `BSF` (`52.7–60.5 Hz`) are separated from each other by `~3–5` bins (`~30–46 Hz`), **but** `FTF` (`8.8–10.0 Hz`) sits in bin `1` next to DC, and `2×BSF` (`105.8–121.0 Hz`) sits within `1–2` bins of `BPFI` (`123.4–135.9 Hz`) and cannot be cleanly resolved without a longer window.

---

## 3. Single-Window Spectrum Figures (`docs/figures/`)

Generated by `data_tools/plot_spectra.py` from `data/processed/hust_features.npz` (`sample_waveforms`, `sample_window_indices`). Each plot shows **one single 5,120-sample (`0.100 s`) window per recording (not an average)**:
- [hust_6206_400W_fft_spectra.png](figures/hust_6206_400W_fft_spectra.png) — `N604.mat[w#66]`, `I604.mat[w#66]`, `O604.mat[w#66]`, `B604.mat[w#40]` (`0–25,600 Hz`, shaded `FFT_BANDS_HZ`).
- [hust_6206_400W_envelope_spectra.png](figures/hust_6206_400W_envelope_spectra.png) — same single windows (`0–1,000 Hz` Hilbert envelope, shaded `ENV_BANDS_HZ`, marked `FTF/2xFTF`, `BSF/2xBSF`, `BPFO/2xBPFO`, `BPFI/2xBPFI`).

---

## 4. Attribution Check Across the Four Presets (`docs/hust_replay_summary.json`)

| Preset / File | Top Attributed Bands (Counts) | 6206 Freqs (`25.0 Hz` assumed / `22.88 Hz` `.mat fs`) | Match Assessment |
|---|---|---|---|
| **Nominal (`N604.mat`, `400 W` load, no fault)** | `fft_band_4_10000-25600Hz` (`135/199`), `fft_band_3_6000-10000Hz` (`19/199`), `skewness` (`15/199`) | None (healthy, higher load) | **`fft_band_4` load confound:** normal `400 W` load shift triggers `fft_band_4 (10–25.6 kHz)` (`4` `M` windows). |
| **Inner (`I604.mat`)** | `env_band_1_100-300Hz` (`139/199`), `env_band_2_300-800Hz` (`60/199`) | `BPFI = 135.79 / 124.28 Hz`, `2×BPFI = 271.58 / 248.56 Hz` | **Good match (under both steady speeds):** `BPFI` and `2×BPFI` lie inside `env_band_1 (100–300 Hz)` *(would shift to `env_band_0` only at the `12.34 Hz` run-up median)*. |
| **Outer (`O604.mat`)** | `fft_band_4_10000-25600Hz` (`199/199`) | `BPFO = 89.21 / 81.64 Hz`, `2×BPFO = 178.42 / 163.28 Hz` | **Does NOT match fundamental (under any speed):** `BPFO` lies in `env_band_0 (5–100 Hz)`, whereas attribution selects `fft_band_4 (10–25.6 kHz)` — the same band triggered by `N604` load changes. |
| **Ball (`B604.mat`)** | `env_band_2_300-800Hz` (`119/148`), `fft_band_4_10000-25600Hz` (`28/148`), `env_band_4` (`1/148`) | `BSF = 57.78 / 52.88 Hz`, `2×BSF = 115.56 / 105.76 Hz` | **Partial/harmonic match only (under both steady speeds):** fundamental `BSF` lies in `env_band_0 (5–100 Hz)`, while attribution hits higher harmonics (`env_band_2`, `300–800 Hz`) and `fft_band_4`. |
