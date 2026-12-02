# FORGE ML Extras — Phase 10: Synthetic Signal Reproducibility Design

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`

---

## 1. Problem Statement

Phase 9 established that `VirtualMachineGenerator` (`backend/app/virtual_lab/signals.py`) coupled harmonic phase initialization (`self._phases`) and per-packet broadband/channel noise into a single `self._rng = np.random.default_rng(config.seed)`. Consequently, changing `config.seed` altered `spindle_vib_crest__mean` with a `17.63×` between-seed-to-within-seed standard deviation ratio.

## 2. Independent Deterministic Stream Architecture

In `VirtualMachineConfig` (`backend/app/virtual_lab/models.py`), add optional backward-compatible seed controls:
- `noise_seed: int | None = None`
- `phase_seed: int | None = None`
- `fault_seed: int | None = None`

In `VirtualMachineGenerator.__init__` (`backend/app/virtual_lab/signals.py`), derive isolated `np.random.Generator` instances via `np.random.SeedSequence`:
1. **Harmonic Phase Stream (`_phase_rng`):** `SeedSequence([phase_seed or config.seed, 101])` — draws `self._phases` once at initialization.
2. **Background Noise Stream (`_noise_rng`):** `SeedSequence([noise_seed or config.seed, 202])` — used exclusively for broadband waveform noise and sensor channel jitter.
3. **Fault Impulse Timing Stream (`_fault_timing_rngs[i]`):** `SeedSequence([fault_master_seed, i, 301])` — adds realistic small stochastic phase/timing jitter (`±1.5%` cycle jitter) to bearing impulse trains (`inner_race`, `outer_race`, `ball_defect`) and transient shock onset offset without touching healthy streams.
4. **Fault Impulse Amplitude Stream (`_fault_amp_rngs[i]`):** `SeedSequence([fault_master_seed, i, 302])` — modulates per-packet fault impulse amplitude (`1.0 ± 0.08` clipped) and `mechanical_looseness` broadband noise without touching healthy streams.

## 3. Guarantees & Backward Compatibility

- Identical `VirtualMachineConfig` + master `seed` → bit-for-bit identical waveforms and packets.
- Changing `noise_seed` leaves `self._phases` identical.
- Changing `phase_seed` leaves the noise sequence identical.
- Changing `fault_seed` / `FaultConfig.seed` leaves all healthy signal components identical.
- Existing CLI scenarios (`python -m app.virtual_lab`) and `VirtualMachineConfig(...)` calls without the new optional fields continue to work unchanged.
- Production `PartIsolationForest`, `MachineBaselineEngine`, EMA, and NAMUR thresholds are **not** modified.
