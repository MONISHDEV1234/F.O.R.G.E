# F.O.R.G.E. v4.0 — 3-Minute Demo Script

## 0. Pre-Demo Launch (Offline-Ready)
From `forge-v4-clean/` (works with Wi-Fi off):
```bash
./run.sh
```
Open `http://localhost:5173` in the browser. (If the backend is unavailable, open `http://localhost:5173/machines/cnc_mill_01?mode=offline-sim` or toggle **Offline-sim mode** in **Advanced / engineer** for deterministic scripted playback with the persistent `"SIMULATED PLAYBACK — scripted scenario, not live model output"` banner; all scenarios and parts in offline-sim mode are labeled `SIMULATED` / `SIMULATED PLAYBACK`, never `real replay`.)

---

## 1. Click Path & Talking Points (~3 Minutes)

1. **Fleet Overview (`/fleet`, 0:00–0:30):**
   - Point out the 3 registered `cnc_mill` machines, their **NAMUR NE 107** badges (`C` during warmup → `N` once active), **Baseline Coverage** badge, and **Overall Risk Index (0–100)**.
   - Click **Open 3D Twin & Inspector →** on `cnc_mill_01`.

2. **Auto-Focus 3D Twin (`/machines/cnc_mill_01`, 0:30–1:15):**
   - At startup, baselines build automatically (~3 s) and the top **Status Headline** reads `"All components normal."`
   - All 6 components display non-overlapping floating health labels (NAMUR color + risk index); faulty `O`/`F` labels pulse.
   - Beside the twin, the **Components (worst first)** list ranks all 6 parts with their explicit data-source badges (`real replay`, `published synthetic`, `SIMULATED`).
   - Clicking any row or 3D part focuses the camera and pauses auto-focus until **Resume auto** is clicked.

3. **Scenarios & Real Dataset Replay (1:15–2:30):**
   - Use the **Scenario** dropdown (or **Start Demo** for the 4-step HUST walkthrough):
     1. **Healthy (Baseline)** (`N604.mat`) → `spindle` stays green (`NAMUR N`), headline reads `"All components normal."`
     2. **Bearing wear (inner)** (`I604.mat`, **real recorded data (replay)**) → camera auto-focuses to `Spindle & Bearings` (`NAMUR F`), headline updates with top deviating feature in `σ`, and the **What to do** recommendation appears from `cnc_mill.json`.
     3. **Bearing wear (outer)** (`O604.mat`, **real recorded data (replay)**) → `Spindle & Bearings` pulses red (`NAMUR F`).
     4. **Bearing wear (ball)** (`B604.mat`, **real recorded data (replay)**) → `Spindle & Bearings` pulses red (`NAMUR F`).
     5. **Unbalance / Misalignment** (MaFaulDa `50 kHz`, **real recorded data (replay)**) → camera auto-focuses to `Drive Motor`, ranked first in **Components**.
     6. **Tool wear (AI4I 2020)** (**published synthetic**) → camera auto-focuses to `Tool & Holder`.
     7. **Overheating / Electrical overload / Coolant loss** (**SIMULATED**) → clearly badged `SIMULATED` on both scenario and affected part.
   - Point out the live **Vibration waveform (replayed real data)** and **Computed features per window** (5 FFT bands) at the bottom, and the per-component **Risk Index** ring gauge, **Component Sensors & Baseline Band**, **Trend Sparkline**, and **Features Deviating Most** cards.
   - Manual sensor override sliders and the **Offline-sim mode** toggle live inside **Advanced / engineer**.

4. **History Page (`/history`, 2:30–3:00):**
   - Click **History** in the top nav to show persisted NAMUR `O`/`F` alert records.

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
- Do **not** claim MaFaulDa or AI4I 2020 are reliably detected like HUST — AI4I 2020 is unbenchmarked synthetic data, and MaFaulDa is **not reliably detected by the current features** (`docs/benchmark.md` §5; earlier `b4fb683`/`611b028` numbers are superseded).
- Do **not** claim CfC forecasting, local LLM polishing, fine-tuning, IMS, RAG, Modbus, OPC UA, or real ESP32 hardware are built — they are roadmap items.
