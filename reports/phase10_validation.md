# FORGE ML Extras — Phase 10: Synthetic Signal Reproducibility Validation Report

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`  
**Verdict:** `PASS`

---

## 1. Executive Summary

Phase 10 resolved the harmonic-phase and noise RNG coupling in `VirtualMachineGenerator` (`backend/app/virtual_lab/signals.py`, `models.py`) by introducing independent `SeedSequence`-derived streams (`phase_seed`, `noise_seed`, `fault_seed`, plus isolated fault impulse timing and amplitude RNGs) while preserving full backward compatibility with `config.seed` and existing CLI scenarios.

- **Reproducibility Regression Tests:** `4` new tests in `TestIndependentRngStreams` (`backend/tests/test_virtual_lab.py`) verify bit-for-bit master-seed reproducibility, noise-seed independence from harmonic phases, phase-seed independence from noise sequences, and fault-seed independence from healthy signal components (`20 passed` in `test_virtual_lab.py`).
- **Isolated Stream Verification (`3200 RPM, load=0.40`, seeds `42, 0, 1, 7, 99`):**  
  - Noise-only (`phase_seed=42`, varying `noise_seed`): `spindle_vib_crest__mean` stays tightly clustered (`1.8991–1.9288`, `between_seed_std = 0.01181`).  
  - Phase-only (`noise_seed=42`, varying `phase_seed`): `spindle_vib_crest__mean` spans `1.7600–1.9288` (`between_seed_std = 0.06128`), preserving physically realistic harmonic interference variability without contaminating noise.
- **Fault Severity & Low-RPM Evaluation:**  
  All `7` faults remain detectable across `severity ∈ {0.35, 0.85}` and `RPM ∈ {600, 1200, 3200}`. As expected from `(f_rot / 53.33)^2` physics scaling, `shaft_imbalance` has lower separation at low RPM (`max Cohen's d = 1.57` at `600 RPM, sev=0.35`, `2.60` at `600 RPM, sev=0.85`, `3.08` at `1200 RPM, sev=0.85`, vs `18.89` at `3200 RPM, sev=0.85`).

![Isolated RNG Crest Comparison](phase10_figures/isolated_rng_crest_comparison.svg)
![Fault RPM and Severity Separation](phase10_figures/fault_rpm_severity_separation.svg)

---

## 2. Modified Files & Artifacts

- Modified: [models.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/app/virtual_lab/models.py), [signals.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/app/virtual_lab/signals.py), [test_virtual_lab.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/tests/test_virtual_lab.py)
- Reports: [phase10_design.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase10_design.md), [phase10_validation.md](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase10_validation.md), [phase10_validation.json](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase10_validation.json)
