# FORGE ML Extras — Phase 9: Signal and Feature Validation Report

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`  
**Verdict:** `CONDITIONAL PASS` (Important signal-generation and operating-condition limitations remain; no production scoring/threshold code modified)

---

## 1. Executive Summary

Phase 9 evaluated the reproducibility of the Phase 6 Virtual Sensor Laboratory (`backend/app/virtual_lab/`) and the operating-condition sensitivity, fault separability, and healthy operating envelope of FORGE's `126`-feature vector (`6` `cnc_mill` parts × `3` sensors × `7` statistics from `backend/app/features/extractors.py`).

**Key Findings:**
1. **Cross-Seed Waveform Variation Originates from Coupled Harmonic Phase Initialization:**  
   At identical `3200 RPM, load=0.40, noise_level=0.02`, `VirtualMachineGenerator` produces nearly invariant `rms` (`0.1937–0.1942`) across seeds `42, 0, 1, 7, 99`, but `crest` varies from `1.7403` (`seed=7`) to `2.0282` (`seed=42`), and `spindle_vib_crest__mean` exhibits a `17.63×` between-seed-to-within-seed std ratio (`0.117727` vs `0.006678`). Isolating noise-only (`phase` fixed from `seed=42`) collapses `crest` spread to `2.0171–2.0268` (`between_std = 0.004518`), whereas phase-only (`noise_level=0.0`) reproduces the full spread (`1.5856–1.8984`, `between_std = 0.131031`).
2. **Operating-Condition Dominance Across the `126`-Feature Vector:**  
   Across a `5 × 6` grid (`RPM ∈ {600, 1200, 1800, 2400, 3200}`, `Load ∈ {0.10, 0.25, 0.40, 0.60, 0.85, 0.90}`, `5` seeds = `150` runs), `67/126` features are **load-dominated** (`load_r2 >= 0.70`), `5/126` are **RPM-dominated** (`rpm_r2 = 1.0`), `23/126` are **seed/phase-sensitive**, and `31/126` are **stable**.
3. **Healthy vs Fault Separation & Low-RPM Weakness:**  
   All `7` injected faults achieve `100%` (`1.0`) 3-sigma detection against matched healthy baselines across all `5` tested operating points. However, `shaft_imbalance` separation drops from `max Cohen's d = 12.33` at `3200 RPM, load=0.40` to `2.04` at `1200 RPM, load=0.25` and `2.88` at `600 RPM, load=0.10` due to `(f_rot / 53.33)^2` speed scaling.
4. **Offline Operating-Condition Envelope & Residual Normalization:**  
   A `9`-point sparse healthy envelope interpolates interior grid points with `0.155` mean `|Z|` error (`0.368` max), explicitly flags out-of-envelope conditions (`4200 RPM / 1.20 load` and `300 RPM / 0.05 load`), and condition-normalized IDW residuals reduce operating-condition `std` on primary load-driven channels by `96.89%`.

All backend regression tests pass without modification: **`123 passed, 5 warnings in 23.67s`**.

---

## 2. Synthetic Signal Reproducibility (Seeds `42, 0, 1, 7, 99` at `3200 RPM, Load=0.40`)

| Mode | Seed `42` Crest | Seed `0` Crest | Seed `1` Crest | Seed `7` Crest | Seed `99` Crest | `spindle_vib_crest__mean` Between-Seed Std |
|---|---:|---:|---:|---:|---:|---:|
| **Coupled (`config.seed`)** | `2.0282` | `1.8200` | `1.9986` | `1.7403` | `1.7624` | `0.117727` (`17.63×` within-seed) |
| **Noise-Only (Fixed Phase)** | `2.0171` | `2.0220` | `2.0268` | `2.0251` | `2.0250` | `0.004518` |
| **Phase-Only (`noise=0.0`)** | `1.8984` | `1.6837` | `1.8612` | `1.5856` | `1.5977` | `0.131031` |

**Diagnosis:** `VirtualMachineGenerator.__init__` draws `self._phases = self._rng.uniform(0.0, 2.0 * math.pi, size=6)` once from `config.seed` and reuses `self._rng` for per-packet broadband noise. Because `self._phases[0:3]` lock the interference pattern of `1x/2x/3x` harmonics inside each `205`-sample (`0.1 s`) synthesis window, cross-seed variation in `crest`, `kurtosis` (`1.627–2.053`), and `spindle_vib_rms__std` (`6.896×` within-seed) is an **implementation coupling**, not random measurement noise. Exposing separate `noise_seed`, `phase_seed`, and `fault_seed` parameters is recommended in a future corrective phase.

![Cross-Seed Crest Factor Comparison](phase9_figures/cross_seed_signal_comparison.svg)
![Noise vs Phase Analysis](phase9_figures/noise_and_phase_analysis.svg)

---

## 3. Operating-Condition Feature Sensitivity (`RPM × Load` Grid)

Across `30` operating points (`RPM ∈ {600, 1200, 1800, 2400, 3200}` × `Load ∈ {0.10, 0.25, 0.40, 0.60, 0.85, 0.90}`) × `5` seeds (`150` runs) plus `2×` noise perturbation (`0.02 -> 0.04`):

- **Load-Dominated (`67/126`):** `spindle_vib_rms__mean` (`load_r2=1.0`, `range=0.04767`), `motor_current__mean` (`load_r2=1.0`, `range=6.4`), `motor_temp__mean` (`load_r2=1.0`, `range=14.4`), `feed_force__mean`, `cutting_force__mean`, `power_draw__mean`, `tool_temp__mean`, etc.
- **RPM-Dominated (`5/126`):** `rpm__mean`, `rpm__min`, `rpm__max`, `rpm__rms`, `rpm__crest` (all `rpm_r2=1.0`).
- **Seed/Phase-Sensitive (`23/126`):** `spindle_vib_crest__*`, `spindle_vib_rms__std/min/max`, `axis_vib_rms__min`, `tool_vib_rms__min`.
- **Stable (`31/126`):** Steady-state `*_roc` and load/RPM-invariant channels (e.g., `coolant_pressure__*`).

![RPM/Load Feature Sensitivity Heatmap](phase9_figures/rpm_load_sensitivity_heatmap.svg)

---

## 4. Healthy vs Fault Separation & Multi-Condition Robustness (`5` Seeds, `severity=0.85`)

| Fault Type | Nominal `3200 / 0.40` Max Cohen's `d` | Nominal Op-Norm `L2` | `600 / 0.10` Max Cohen's `d` | `1200 / 0.25` Max Cohen's `d` | `2400 / 0.60` Max Cohen's `d` | `3200 / 0.85` Max Cohen's `d` | Primary Discriminating Feature (Nominal) |
|---|---:|---:|---:|---:|---:|---:|---|
| `inner_race` | `348.52` | `112.795` | `480.78` | `151.66` | `455.68` | `310.59` | `spindle_vib_rms__rms` (`CV=0.0015`) |
| `outer_race` | `343.05` | `71.535` | `745.00` | `895.76` | `88.77` | `288.05` | `spindle_vib_rms__mean` (`CV=0.0015`) |
| `ball_defect` | `200.12` | `93.199` | `184.66` | `50.07` | `121.24` | `165.07` | `spindle_vib_rms__mean` (`CV=0.0021`) |
| `shaft_imbalance` | `12.33` | `13.040` | **`2.88`** | **`2.04`** | `5.07` | `9.73` | `axis_vib_rms__max` (`CV=0.0794`) |
| `misalignment` | `45.38` | `18.895` | `50.30` | `48.37` | `43.03` | `39.43` | `motor_vib_rms__min` (`CV=0.0267`) |
| `mechanical_looseness` | `17.72` | `13.262` | `26.40` | `19.18` | `24.48` | `14.39` | `spindle_vib_rms__max` (`CV=0.0557`) |
| `transient_shock` | `1384.20` | `85.898` | `669.89` | `733.62` | `639.85` | `1154.08` | `spindle_vib_rms__rms` (`CV=0.0004`) |

![Healthy vs Fault Distributions at Nominal](phase9_figures/healthy_vs_fault_distributions.svg)
![Per-Fault Separation Across Operating Points](phase9_figures/per_fault_separation.svg)

---

## 5. Operating-Condition Envelope & Offline Candidates

- **Sparse (`9`-point) vs Dense (`30`-point) Interpolation:** Mean interior `|Z|` error = `0.155` (`max = 0.368`).
- **Out-of-Envelope Detection:** Unfamiliar points `overspeed_highload_4200_1.20` (`nearest_ref_dist=0.5372`) and `underspeed_300_0.05` (`nearest_ref_dist=0.1312`) are both explicitly flagged `in_envelope = false, out_of_envelope_warning = true` rather than assumed healthy (`mean_residual_z ≈ 15850` due to near-zero steady-state `*_roc` scales).
- **Condition-Normalized Residuals:** Leave-one-out IDW conditioning reduces operating-condition `std` by `96.89%` across `spindle_vib_rms__mean`, `motor_current__mean`, `feed_force__mean`, `cutting_force__mean`, and `power_draw__mean`.

![Operating-Condition Envelope](phase9_figures/operating_condition_envelope.svg)

---

## 6. Regression Verification & Artifacts

- **Test Suite:** `backend/venv/bin/pytest -q backend/tests` → **`123 passed, 5 warnings in 23.67s`** (exit code `0`).
- **Production Code Modified:** None.
- **Reports & Figures:**
  - [phase9_design.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_design.md)
  - [phase9_validation.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_validation.md)
  - [phase9_validation.json](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_validation.json)
  - [cross_seed_signal_comparison.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_figures/cross_seed_signal_comparison.svg)
  - [rpm_load_sensitivity_heatmap.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_figures/rpm_load_sensitivity_heatmap.svg)
  - [healthy_vs_fault_distributions.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_figures/healthy_vs_fault_distributions.svg)
  - [operating_condition_envelope.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_figures/operating_condition_envelope.svg)
  - [per_fault_separation.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_figures/per_fault_separation.svg)
  - [noise_and_phase_analysis.svg](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase9_figures/noise_and_phase_analysis.svg)
