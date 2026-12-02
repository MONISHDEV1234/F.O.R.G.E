# FORGE ML Extras — Phase 6: Virtual Sensor Laboratory Design

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras`

---

## 1. Purpose & Scope

The Virtual Sensor Laboratory (`backend/app/virtual_lab/`) is a deterministic, software-only synthetic telemetry generator and `/api/ingest` integration harness. It enables reproducible end-to-end testing of FORGE's ingestion validation, feature extraction, baseline learning, IsolationForest scoring, Z-score attribution, NAMUR NE 107 mapping, EMA smoothing, SQLite persistence, and alert/API responses without requiring physical hardware.

> **Important Epistemic Boundary:** All generated signals are physics-inspired synthetic waveforms and summary channels. They are **not** experimentally validated physical simulations and must never be presented as physical bearing or machine validation evidence.

---

## 2. Integration with Existing FORGE Architecture

- **Ingest Endpoint:** `POST /api/ingest` (`IngestPacket`: `machine_id`, `device_id`, `ts`, `channels: dict[str, float]`), authenticated via `X-Device-Key`.
- **Target Machine Type:** `cnc_mill` (`backend/config/machines/cnc_mill.json`), 6 parts × 3 channels = **18 channels** (`spindle_vib_rms`, `spindle_vib_crest`, `rpm`, `motor_current`, `motor_temp`, `motor_vib_rms`, `feed_force`, `axis_vib_rms`, `position_error`, `coolant_flow`, `coolant_temp`, `coolant_pressure`, `cutting_force`, `tool_vib_rms`, `tool_temp`, `power_draw`, `cabinet_temp`, `voltage_ripple`), all within `CHANNEL_RANGES` (`backend/app/ingest/schemas.py`).
- **Monitoring Readback:** Optional polling of `GET /api/machines/{machine_id}` to record model `overall_risk`, `namur_code`, and per-part outputs separately from injected fault ground truth.
- **No Bypass / No Model Coupling:** The generator never imports or calls `PartIsolationForest`, `MachineBaselineEngine`, or `map_namur()` to shape signals.

---

## 3. Package Layout (`backend/app/virtual_lab/`)

1. **`models.py`:** Typed dataclasses for `VirtualMachineConfig`, `FaultConfig`, `OperatingTransition`, `SensorFailureConfig`, `GeneratedPacket`, and `RunSummary`.
2. **`signals.py`:** Deterministic `VirtualMachineGenerator` using `numpy.random.default_rng(seed)` per machine instance:
   - Derives `f_rot = rpm / 60.0` Hz.
   - Synthesizes an internal high-rate vibration waveform segment (`fs_hz`, e.g., `2048 Hz` over window `dt`) combining fundamental (`1× f_rot`), harmonics (`2×, 3× f_rot`), load-scaled broadband background noise, optional amplitude modulation, and slow baseline drift, then computes RMS and crest factor (`peak / rms`) for `spindle_vib_rms`, `spindle_vib_crest`, `motor_vib_rms`, `axis_vib_rms`, and `tool_vib_rms` (plus optional multi-axis components when `axes > 1`).
   - Computes coupled machine channels (`motor_current`, `power_draw`, `motor_temp`, `cutting_force`, `feed_force`, `coolant_*`, `cabinet_temp`, `voltage_ripple`) as functions of `rpm`, `load`, and deterministic noise.
   - **Fault Injection Signatures (signal-level only):**
     - `healthy`: nominal baseline.
     - `inner_race`: periodic impulse train at `BPFI_ratio * f_rot` (`~5.4 * f_rot`) with `1× f_rot` amplitude modulation (simulating load-zone passage), elevating crest factor and RMS.
     - `outer_race`: stationary periodic impulse train at `BPFO_ratio * f_rot` (`~3.6 * f_rot`).
     - `ball_defect`: impulse train at `BSF_ratio * f_rot` (`~2.3 * f_rot`) with cage-frequency modulation.
     - `shaft_imbalance`: `1× f_rot` sinusoidal amplitude growth proportional to `severity * (f_rot / f_ref)^2`.
     - `misalignment`: `2× f_rot` and `3× f_rot` harmonic amplification + elevated `motor_vib_rms` / `axis_vib_rms`.
     - `mechanical_looseness`: sub-harmonic (`0.5× f_rot`) + broad harmonic comb (`1×..5× f_rot`) + increased variance.
     - `transient_shock`: short-duration high-amplitude damped exponential impulse (`exp(-t / tau)`), spiking `crest` and `rms` briefly.
   - **Operating Transitions:** Piecewise-linear ramps or step transitions for `rpm` and `load` (`[0.0, 1.0+]`).
   - **Sensor Failures:** `disconnect` (stops emitting packets), `reconnect` (resumes cleanly), `missing_samples` (omits configured channels), `delayed_packet` (lags `ts` within `OOO_TOLERANCE_S`), `duplicate_ts` (repeats prior `ts`), `out_of_order` (lags `ts` beyond `OOO_HARD_REJECT_S`), `excessive_noise` (elevates noise sigma), `stuck_sensor` (freezes channel value), and `non_finite` (injects `NaN`/`Inf` to verify API rejection).
3. **`scenarios.py`:** Reusable factory functions for Scenarios A–G (`healthy_baseline`, `load_transition`, `rpm_transition`, `bearing_fault`, `multi_machine`, `sensor_disconnect`, `combined_robustness`).
4. **`runner.py`:** Bounded-queue (`queue.Queue(maxsize=256)`) transmission runner with explicit blocking backpressure (`put(..., block=True)` — zero silent drops) supporting both live HTTP (`urllib.request`) and in-process FastAPI `TestClient`, producing a reconciled `RunSummary`.
5. **`__main__.py`:** CLI entrypoint (`python -m app.virtual_lab`).
