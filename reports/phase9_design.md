# FORGE ML Extras — Phase 9: Signal and Feature Validation Design

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`  
**Scope:** Software-only research and validation (read-only on production ML/scoring code).

---

## 1. Inspection Summary

### 1.1 Feature Extraction (`backend/app/features/extractors.py`, `windows.py`, `config/machines/cnc_mill.json`)
- **Machine Topology:** `cnc_mill` defines `6` parts (`spindle`, `drive_motor`, `ball_screw`, `coolant`, `tool_holder`, `electrical_cabinet`), each with `3` sensors (`18` channels total).
- **Feature Vector:** `extract_part_features()` computes `7` deterministic statistics per sensor (`mean`, `std`, `min`, `max`, `rms`, `roc`, `crest`), yielding `21` features per part and `126` features per machine over a `TimeRollingBuffer` (`window_seconds=5.0`, `min_samples=3`).
- **Rate of Change (`roc`):** Computed as `(vals[-1] - vals[0]) / total_dt`, making it sensitive to any monotonic ramp across the `5.0 s` window.

### 1.2 Virtual Signal Generator (`backend/app/virtual_lab/signals.py`, `models.py`, `scenarios.py`)
- **RNG Coupling:** `VirtualMachineGenerator.__init__` creates a single `self._rng = np.random.default_rng(config.seed)` and immediately draws `self._phases = self._rng.uniform(0.0, 2.0 * math.pi, size=6)` for harmonic phase offsets, then reuses `self._rng` for per-packet broadband noise and channel jitter. Fault stochasticity (`mechanical_looseness`) uses `self._fault_rngs[i] = np.random.default_rng(f.seed + i)`.
- **Harmonic Synthesis (`_synthesize_waveform`):** Synthesizes `n_samples = max(64, round(internal_fs_hz / sample_hz))` (`205` samples at `2048 Hz / 10 Hz`) of `1x`, `2x`, `3x` rotational harmonics (`f_rot = rpm / 60.0`) with `load_gain = 1.0 + 0.35 * load` and `drift = 1.0 + drift_per_min * (elapsed_s / 60.0)`.
- **Why Cross-Seed Phase Shifts Occur:** Because `self._phases[0:3]` are sampled once at initialization from `config.seed`, different seeds lock in different constructive/destructive interference patterns among `1x`, `2x`, and `3x` harmonics. This directly shifts `peak` and `spindle_vib_crest = peak / rms`, explaining Phase 8's `34.45σ` cross-seed shift on `spindle_vib_crest__mean`.
- **Operating-Point Channel Coupling:** Channels such as `rpm`, `motor_current`, `motor_temp`, `feed_force`, `cutting_force`, `power_draw`, `tool_temp`, `coolant_flow`, `coolant_temp`, `cabinet_temp`, `voltage_ripple`, and vibration RMS channels (`spindle_vib_rms`, `motor_vib_rms`, `axis_vib_rms`, `tool_vib_rms`) have explicit linear `load` and/or `rpm` dependence.

---

## 2. Experimental Plan

All experiments run **offline** in a scratch script (`phase9_analysis.py`) without modifying production `PartIsolationForest`, `MachineBaselineEngine`, EMA, NAMUR thresholds, or `/api/ingest`.

1. **Experiment A — Synthetic Signal Reproducibility (Section 2):**
   - Fixed operating point (`rpm=3200.0`, `load=0.40`, `sample_hz=10.0`, `internal_fs_hz=2048.0`, `noise_level=0.02`, `cnc_mill`).
   - Seeds: `42, 0, 1, 7, 99` (`200` packets = `20.0 s` each, steady-state after `5.0 s` warmup).
   - Measure raw waveform stats (`mean`, `std`, `rms`, `crest`, `peak`, `kurtosis`) and extracted feature distributions (`126` features).
   - Isolate deterministic vs stochastic components by varying: (i) noise-only (`noise_level=0.02` vs `0.0`), (ii) harmonic phase-only (fixing noise seed, varying phase seed), and (iii) coupled seed.

2. **Experiment B — Operating-Condition Feature Sensitivity (Section 3):**
   - Full grid: `RPM ∈ {600, 1200, 1800, 2400, 3200}` × `Load ∈ {0.10, 0.25, 0.40, 0.60, 0.85, 0.90}` (`30` conditions × `5` seeds = `150` runs).
   - Also measure noise sensitivity (`noise_level = 0.02` vs `0.04`).
   - For all `126` features, compute mean, std, range, Δ with RPM, Δ with load, cross-seed CV/std, and noise sensitivity, and classify features as RPM-dominated, load-dominated, noise-sensitive, or seed-phase-sensitive.

3. **Experiment C — Healthy vs Fault Feature Separation (Section 4 & Section 6):**
   - Compare `healthy` against all `7` faults (`inner_race`, `outer_race`, `ball_defect`, `shaft_imbalance`, `misalignment`, `mechanical_looseness`, `transient_shock`) at `severity=0.85` across `5` seeds (`42, 0, 1, 7, 99`).
   - Evaluate at nominal (`3200 RPM, load=0.40`) and across multiple `(RPM, load)` combinations (`(600, 0.10)`, `(1200, 0.25)`, `(2400, 0.60)`, `(3200, 0.85)`).
   - Compute per-feature Cohen's `d` / standardized separation, detectability, fault specificity, and failure conditions (e.g., `shaft_imbalance` speed scaling `(f_rot / 53.33)^2` at low RPM).

4. **Experiment D — Offline Operating-Condition Envelope & Candidate Improvements (Sections 5 & 7):**
   - Build an offline `(RPM, load)` k-NN / bilinear healthy feature envelope on a sparse vs dense grid.
   - Measure interpolation error, extrapolation error, and explicit out-of-envelope uncertainty flagging (ensuring unfamiliar conditions are never marked healthy).
   - Evaluate offline candidates:
     1. Decoupled `noise_seed`, `phase_seed`, and `fault_seed` controls (verifying deterministic reproducibility without artificially inflating fault separability).
     2. Operating-condition-normalized (residual) feature analysis across the `(RPM, load)` grid.
     3. Out-of-envelope warning metrics.

---

## 3. Safety & Epistemic Constraints

- Production scoring (`PartIsolationForest`), `MachineBaselineEngine`, EMA (`0.25`), NAMUR thresholds (`35/55/80`), and `/api/ingest` remain untouched.
- Synthetic fault labels are kept strictly separate from model outputs and are not treated as physical validation.
- Any recommended code changes will be deferred to a separate corrective phase.
