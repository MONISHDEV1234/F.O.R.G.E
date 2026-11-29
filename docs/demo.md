# F.O.R.G.E. v4.0 — 3-Minute Demo Script

## 0. Pre-Demo Launch (Offline-Ready)
From `forge-v4-clean/` (works with Wi-Fi off):
```bash
./run.sh
```
Open `http://localhost:5173` in the browser.

---

## 1. Click Path & Talking Points (~3 Minutes)

1. **Fleet Overview (`/fleet`, 0:00–0:40):**
   - Point out the 3 registered `cnc_mill` machines (`data source: simulated`), their **NAMUR NE 107** badges (`C` during warmup → `N` once active), **Baseline Coverage** badge, and **Overall Risk Index (0–100)**.
   - Click **Open 3D Twin & Inspector →** on `cnc_mill_01`.

2. **Procedural 3D Twin & Part Drill-In (`/machines/cnc_mill_01`, 0:40–1:30):**
   - Click the machine housing: enclosure panels fade transparent.
   - Click **Spindle & Bearings** (or any part): camera flies smoothly to the part (`cnc_mill.json` camera coords).
   - Point out the **Part Inspector Panel**:
     - **Risk Index (0–100)** — explicitly note it is a heuristic severity index, **not** a probability.
     - **Z-Score Attribution ("Features Deviating Most")** — reports which features deviate most from the healthy baseline (not a fault-type classifier).
     - Explicit UI note: *"Parts other than the HUST-driven spindle bearing use simulated data."*

3. **Real HUST 6206 Replay Presets (1:30–2:30):**
   - Click **Start Demo** (or individual presets in **HUST 6206 Replay Presets**; baseline `N600 + N602` at 0/200 W → replay at 400 W on `cnc_mill_01/spindle` while the other 5 parts stay simulated):
     1. **Nominal** (`N604.mat`) → `spindle` stays green (`NAMUR N`, `risk_ema` median `18.47`).
     2. **Inner** (`I604.mat`) → `spindle` pulses red (`NAMUR F`, `risk_ema` median `99.55`), attribution shifts to `env_band_1_100-300Hz` / `env_band_2_300-800Hz`.
     3. **Outer** (`O604.mat`) → `spindle` pulses red (`NAMUR F`, `risk_ema` median `96.16`), template explanation reads *"High-frequency vibration deviating from baseline; inspect bearing housing"* (never claims a confirmed fault type).
     4. **Ball** (`B604.mat`) → `spindle` pulses red (`NAMUR F`, `risk_ema` median `99.61`), attribution shifts to `env_band_2_300-800Hz`.
   - Point out the live **HUST bearing vibration (replayed real data)** panel (128-sample excerpt from the file's real recorded 5,120-sample window stored in `hust_features.npz`) and the **FFT Band Energy Spectrum (Hz) — Computed Features** bars.

4. **History Page (`/history`, 2:30–3:00):**
   - Click **History** in the top nav to show persisted NAMUR `O`/`F` alert records with timestamps, top deviating feature, and template explanations.

---

## 2. Numbers Allowed to Quote (From `docs/benchmark.md` Only)
- **Pooled Primary HUST (19 features, 3-load rotation, `150.0 s` held-out normal, `84.3%` fault prevalence):**
  - AUROC: **`0.9663`** (`95%` file-bootstrap CI: `[0.9125, 0.9978]`)
  - Window FAR (normal): **`7.10%`** (`95%` CI: `[0.84%, 15.58%]`, `27` false episodes in `150.0 s`)
  - Fault Recall (window): **`93.37%`** (`95%` CI: `[88.69%, 97.39%]`, `82 / 84` fault files detected)
  - Weakest class: `outer` at **`80.17%`** (`[61.14%, 97.76%]`, missed `O602.mat` and `O802.mat`)
- **Cross-bearing stress test:** AUROC `0.9923`, but **`38.27%` window FAR** (`23` episodes in `60.0 s`) — proves per-machine baselines are required.

---

## 3. Claims NOT to Make
- Do **not** quote an hourly false-alarm rate (`FA/hr`) — `150.0 s` of normal data is too short.
- Do **not** quote `100%` secondary/Protocol-3 recall without stating the `38.27%` / `10.18%` normal FAR.
- Do **not** call the Risk Index a "probability" or claim Z-score attribution is a "fault-type classifier".
- Do **not** claim CfC forecasting, local LLM polishing, fine-tuning, IMS, RAG, Modbus, OPC UA, or real ESP32 hardware are built — they are roadmap items.
