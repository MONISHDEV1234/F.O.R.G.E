# F.O.R.G.E. v4.0 — Judge-Visit Checklist

> **Ground rules:** Only quote numbers from [docs/benchmark.md](benchmark.md). Never present unbenchmarked/experimental modules as validated product capabilities. Mark unknown site-specific details as `TODO`.

---

## a) Before the Visit (10-Minute Setup)

1. **Stop any stale servers & reset cleanly** (or run preflight):
   ```bash
   cd /home/dark/Documents/FORGE/forge-v4-clean
   ./scripts/preflight.sh
   ```
   Or reset the demo SQLite DB and start fresh:
   ```bash
   ./scripts/demo_reset.sh
   ```
2. **Start the live stack** (if not already started by `demo_reset.sh`):
   ```bash
   ./run.sh
   ```
   Wait until `READY:` prints (`Backend: http://127.0.0.1:8000`, `Frontend: http://127.0.0.1:5173`).
3. **Verify offline state:** Confirm `GEMINI_API_KEY=` and `LOCAL_LLM_MODEL_PATH=` are blank in `.env`, and `FORGE_EXPLAIN_LLM=0`, `FORGE_CNN_HINT=0` (see [docs/pitch_claims.md](pitch_claims.md) §(e)).
4. **Tabs to open in browser:**
   - **Tab 1:** `http://127.0.0.1:5173/machines/cnc_mill_01` (primary 3D Digital Twin view).
   - **Tab 2:** `http://127.0.0.1:5173/fleet` (Fleet overview, optional quick glance).
   - **Tab 3 (reference):** `docs/benchmark.md` open locally in editor/viewer for Q&A.
5. **Warm up the 3D scene & baseline:**
   - Wait ~10–20 s on `/machines/cnc_mill_01` until the top health banner shows `Connected` and the headline reads `"All components normal."` (`NAMUR N`).
   - **Low graphics advice:** If running on CPU/integrated graphics or if frame rate drops during screen-share, enable the **Low graphics** toggle in the 3D Twin toolbar (disables sparks/chips/particle effects and caps pixel ratio).
   - **TODO (presenter):** Confirm display resolution (`1440×900` or `1080p`), Wi-Fi off state if demonstrating air-gapped mode, and screen-recording backup location.

---

## b) Five-Minute Walkthrough Script

| Time | Segment | Actions & Exact Talking Points |
|---|---|---|
| **0:00–0:30** | **One-sentence pitch** | *"F.O.R.G.E. is an offline-first industrial machine-health twin that learns each component's healthy vibration baseline in ~20 seconds with zero failure labels, maps anomalies to NAMUR NE 107 states, and explains which spectral/time features deviated."* |
| **0:30–1:15** | **Healthy state** | Point out **Healthy (Baseline)** (`N604.mat` on `spindle`), green `NAMUR N`, `All components normal`, and the data-source badges (`real replay` on Spindle vs `SIMULATED` on Coolant/Cabinet/Ball Screw). |
| **1:15–2:30** | **Fault replay (judge picks a file)** | Open **Pick a HUST file** dropdown and let the judge pick a held-out file (e.g. `I604.mat`, `O604.mat`, or `B604.mat`). Show `Spindle & Bearings` turning `NAMUR F`, camera auto-focusing, ranked components reordering, and Z-score feature attribution (`σ`). Click **Resume auto** if you orbited manually. |
| **2:30–3:15** | **Raw waveform & spectrum + frequency facts** | Show the bottom **Vibration waveform (replayed real data)** (`1,024` samples @ `51.2 kHz`) and **Computed features per window** (`5` FFT bands up to `25.6 kHz` Nyquist). Note `5,120`-sample (`0.100 s`) windows with `50%` overlap, and explain honestly that Z-score attribution highlights deviating bands rather than diagnosing fault type (`docs/benchmark.md` §3.4). |
| **3:15–4:00** | **Benchmark evidence & limitations** | Quote **Pooled Primary HUST (19 features, 3-load rotation)**: AUROC `0.9663` `[0.9125, 0.9978]`, Fault Recall `93.37%` `[88.69%, 97.39%]` (`82/84` files), Window FAR `7.10%` `[0.84%, 15.58%]` (`27` false episodes in `150.0 s` normal). State limits upfront: `O602.mat` & `O802.mat` missed in Rot 3, Rotation 2 FAR `18.39%`, and MaFaulDa unbalance/misalignment is **not reliably detected** (`docs/benchmark.md` §5). |
| **4:00–4:30** | **Ingest / edge-node demo** | Note one `POST /api/ingest` contract with device-key auth accepts simulator, HUST replay, CSV, and `edge/edge_node_sim.py` HTTP streams (see `docs/pitch_claims.md` §(d)). |
| **4:30–5:00** | **Hand controls to the judge** | Let the judge orbit/zoom the 3D twin, click parts to inspect, pick another HUST file, or open **History** (`/history`) to view persisted `O`/`F` alerts. |

---

## c) Numbers Allowed vs Claims NOT Allowed

### Allowed Numbers (Copied from [docs/benchmark.md](benchmark.md))
- **Pooled Primary HUST (`evaluate_hust.py` Protocol 1, 19 features, 3-load rotation, `150.0 s` held-out normal, `84.3%` prevalence):**
  - AUROC: **`0.9663`** (`95%` file-bootstrap CI: `[0.9125, 0.9978]`)
  - Window FAR (normal): **`7.10%`** (`95%` CI: `[0.84%, 15.58%]`, `27` false episodes in `150.0 s`)
  - Fault Recall (window): **`93.37%`** (`95%` CI: `[88.69%, 97.39%]`, `82 / 84` fault files detected)
  - Weakest class (`outer`): **`80.17%`** (`95%` CI: `[61.14%, 97.76%]`; missed `O602.mat` and `O802.mat` in Rotation 3)
- **Cross-Bearing Stress Test (HUST Protocol 2, train `6204+6205`, val `6206`, test `6207+6208`):**
  - AUROC: **`0.9923`** (`95%` CI: `[0.9805, 1.0000]`), Window FAR **`38.27%`** (`23` episodes in `60.0 s`), Recall `100.00%` — proves per-machine baselines are required.
- **2-Load Coverage (HUST Protocol 3, 19 features):**
  - Pooled AUROC **`0.9628`** `[0.8910, 0.9994]`, Normal NAMUR `M` **`6.26%`**, Normal FAR (`O/F`) **`10.18%`**, Fault Recall **`100.00%`** (`00+02 → 04` drops `04` NAMUR `M` to `1.81%`).

### Claims & Numbers NOT Allowed
- **Do NOT claim** CNN fault-type classifier accuracy or metrics (experimental only; `FORGE_CNN_HINT=0`).
- **Do NOT claim** local LLM explanation latency or acceptance numbers unless measured on the demo machine (`FORGE_EXPLAIN_LLM=0`).
- **Do NOT claim** CfC forecasting, IMS, OPC UA, Modbus, CMMS, or real ESP32 hardware are built (roadmap only).
- **Do NOT quote** old slide metrics, hourly false-alarm rates (`FA/hr`), or `100%` secondary/Protocol-3 recall without the `38.27%` / `10.18%` FAR.
- **Do NOT claim** reliable detection on MaFaulDa `unbalance` or `misalignment` (current features fail speed extrapolation and do not reliably detect `horizontal_misalignment`; see `docs/benchmark.md` §5).

---

## d) Likely Questions & Honest Answers

1. **Zero-label training:** Each part trains an unsupervised `IsolationForest` solely on healthy baseline windows; no failure labels are required (`docs/pitch_claims.md` §(d)).
2. **Why not an LSTM?** LSTMs need large labeled or long run-to-failure sequences and heavier inference. Per-part `IsolationForest` + Z-score attribution runs in milliseconds on CPU after ~10–20 s of healthy warmup (`docs/pitch_claims.md` §(d)).
3. **Circular evaluation:** All HUST splits are strictly **by file** (never by window), using 3-way load rotations (`00/02/04`), validation-calibrated `(q, k, n)`, and 1,000-iteration file-level bootstrap CIs (`docs/benchmark.md` §1, `docs/pitch_claims.md` §(d)).
4. **How it handles load changes:** Detection is load-dependent: Rotation 2 (`train N@02 → test @00`) has `18.39%` FAR (`25` episodes in `50.0 s`), and training on `N600+N602 → N604` triggers `57/199` `M` windows. Training on 2 loads (`00+02 → 04`) drops `04` `M` rate to `1.81%` (`docs/benchmark.md` §1.1, §3.2; `docs/limitations.md` §2).
5. **False alarms:** Pooled HUST primary has `7.10%` window FAR (`27` episodes in `150.0 s` held-out normal). Because `150.0 s` is too short, we never extrapolate an hourly `FA/hr` (`docs/benchmark.md` §1.1; `docs/limitations.md` §4).
6. **Sampling rate & window/FFT facts:** HUST is `51,200 Hz`, `5,120` samples (`0.100 s`), `50%` overlap (`2,560` hop), `5` FFT bands (`0–25,600 Hz` Nyquist) + `5` Hilbert envelope bands (`5–5,000 Hz`). MaFaulDa is `50,000 Hz`, `5,000` samples (`0.100 s`) (`docs/benchmark.md` §1, §5; `docs/data.md`).
7. **Bearing fault frequencies & attribution match:** At `1,500 RPM` (`25.0 Hz`), e.g. 6206 has `BPFO = 89.21 Hz`, `BPFI = 135.79 Hz`, `BSF = 57.78 Hz`. `inner` (`I604`) hits `env_band_1 (100–300 Hz)` containing `BPFI`, whereas `ball` (`B604`) hits harmonics in `env_band_2 (300–800 Hz)` and `outer` (`O604`) hits `fft_band_4 (10–25.6 kHz)`—which also triggers on normal `400 W` load (`N604`). Thus attribution is **not** a fault-type diagnosis (`docs/benchmark.md` §3.4; `docs/limitations.md` §5).
8. **Hardware readiness:** `POST /api/ingest` accepts simulator, HUST replay, CSV, and `edge/edge_node_sim.py` HTTP streams with device-key auth (`docs/pitch_claims.md` §(d)).
9. **What is simulated:** `ball_screw`, `coolant`, and `electrical_cabinet` are `SIMULATED`; `tool_holder` replays UCI AI4I 2020 (`published synthetic`); only `spindle` (HUST) and `drive_motor` (MaFaulDa when local NPZ is present) replay real lab recordings (`docs/pitch_claims.md` §(d)).
10. **Local LLM latency:** `FORGE_EXPLAIN_LLM=0` by default; no live latency is claimed until measured on the target machine (`docs/pitch_claims.md` §(e); `TODO` if measured before visit).
11. **MaFaulDa limits:** Only `normal` (`49`), `imbalance` (`333` raw, `24` sampled `seed=42`), and `horizontal_misalignment` (`197` raw, `24` sampled `seed=42`) were downloaded; no license is stated on the source page; raw files are not redistributed; current features fail speed extrapolation (`AUROC 0.4302`) and do not reliably detect `horizontal_misalignment` (`docs/data.md`, `docs/benchmark.md` §5, `docs/limitations.md` §7).

### How to Answer Frequency Questions (From `docs/frequency_facts.md`)
- **Sampling rate & `.mat` `fs` field:** HUST is `51,200 Hz` (`512,000 samples / 10.000 s`); per the HUST paper (`10.1186/s13104-023-06400-4`), `.mat` `fs` is the steady-state shaft frequency in Hz (`~24.8 Hz` at `0 W`, `~22.9 Hz` at `400 W`), while `.mat` `rpm` is the run-up ramp (`740.2 RPM` median). MaFaulDa is `50,000 Hz`.
- **Window & FFT math:** `5,120` samples (`0.100 s`), `50%` overlap, `df = 10.0 Hz/bin`, Nyquist `25,600 Hz` (`docs/frequency_facts.md` §1).
- **Replay rate vs sampling rate:** `~40` feature windows/s in replay (`STREAM_HZ = 10` = `10` SSE updates/s to UI) vs `51,200 Hz` raw sampling rate (`docs/frequency_facts.md` §1).
- **Fault frequencies & attribution:** Contact angle $\alpha = 0^\circ$ is **assumed**, and `1,500 RPM` (`25.0 Hz`) overestimates `400 W` shaft speed (`~1,373 RPM` / `22.88 Hz` from `.mat fs`) by `~9.3%`. Under both steady speeds, `I604` matches `env_band_1 (100–300 Hz)`, `B604` hits `env_band_2` harmonics, and `O604` hits `fft_band_4 (10–25.6 kHz)` — which also fires on normal `400 W` load (`N604`) (`docs/frequency_facts.md` §2, §4). Show `docs/figures/hust_6206_400W_envelope_spectra.png` if asked.

---

## e) If Something Breaks (Fallback Steps)

1. **Quick restart:** Run `./scripts/demo_reset.sh` (clears demo SQLite DB after confirmation and restarts `./run.sh`).
2. **3D lag / high frame times:** Turn on **Low graphics** in the 3D Twin toolbar.
3. **Backend unreachable / emergency browser fallback:** Open `http://127.0.0.1:5173/machines/cnc_mill_01?mode=offline-sim`.
   - **Mandatory disclosure:** Describe `?mode=offline-sim` explicitly as **deterministic scripted playback (not live model output)**, matching the persistent `"SIMULATED PLAYBACK — scripted scenario, not live model output"` banner (`docs/pitch_claims.md` §(d)).
4. **Backup video / benchmark-only walkthrough:**
   - **Backup video path:** `TODO` (record a clean walkthrough clip to `docs/screenshots/` or local desktop before the visit).
   - **Benchmark-only fallback:** Walk through [docs/benchmark.md](benchmark.md) and [docs/screenshots/](screenshots/) directly.

---

## f) After the Visit

1. Log every judge question, any unexpected UI/model behavior, and any missing docs (such as `docs/frequency_facts.md`) in a dated note under `docs/` (e.g. `docs/judge_visit_notes.md` — `TODO` after visit).
2. File concrete fixes on a new branch; do not modify benchmark numbers without re-running the reproducible scripts.
