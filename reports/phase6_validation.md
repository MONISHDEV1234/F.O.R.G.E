# FORGE ML Extras — Phase 6: Virtual Sensor Laboratory Validation

**Date:** 2026-12-02  
**Project:** `/home/dark/Documents/FORGE/forge-ml-extras` (branch `ml-extras`)  
**Verdict:** `PASS`

---

## 1. Executive Summary

Implemented a deterministic, software-only Virtual Sensor Laboratory (`backend/app/virtual_lab/`) that generates physics-inspired rotating machinery telemetry, injects 8 configurable fault signatures, simulates RPM/load operating transitions and 8 sensor-failure modes, and transmits packets through FORGE's real `POST /api/ingest` endpoint via a bounded-queue (`queue.Queue(maxsize=256)`) runner with explicit blocking backpressure and zero silent drops.

- **Test Suite (`backend/venv/bin/pytest -q backend/tests`):** **123 passed, 0 failed, 5 warnings** (`33.49s`), including **16/16** new tests in `backend/tests/test_virtual_lab.py`.
- **Packet Accounting:** 100% reconciliation (`generated == submitted == accepted + rejected + tx_errors`) across all 7 scenarios.
- **Multi-Machine Scaling:** With Phase 5 per-machine locking intact, 3 and 5 concurrent virtual machines sustained **29.40–29.49 pps** at the 30 Hz aggregate target (`0` rejected, `0` errors).

> **Epistemic Boundary:** All Phase 6 signals are physics-inspired synthetic data for software integration testing. They are **not** experimentally validated physical bearing measurements, and production IsolationForest parameters and NAMUR thresholds were **not** modified.

---

## 2. Architecture & Integration Points

- **Design Doc:** `reports/phase6_design.md`
- **Package (`backend/app/virtual_lab/`):**
  - `models.py` — `VirtualMachineConfig`, `FaultConfig`, `OperatingTransition`, `SensorFailureConfig`, `GeneratedPacket`, `RunSummary`
  - `signals.py` — `VirtualMachineGenerator` (`np.random.default_rng(seed)`, `f_rot = rpm / 60.0`, harmonics, load scaling, drift, 8 fault transforms, 8 sensor failures)
  - `scenarios.py` — Scenarios A–G (`healthy_baseline`, `load_transition`, `rpm_transition`, `bearing_fault`, `multi_machine`, `sensor_disconnect`, `combined_robustness`)
  - `runner.py` — `VirtualLabRunner` (bounded queue `maxsize=256`, `POST /api/ingest`, optional `GET /api/machines/{id}` readback)
  - `__main__.py` — CLI (`python -m app.virtual_lab`)

---

## 3. Scenario Execution Results (Real `/api/ingest`, `seed=42`, `sample_hz=10.0`, `duration=6.0s`)

| Scenario | Generated | Submitted | Accepted | Rejected | Errors | Queue HWM | Avg / p95 Latency (ms) | Model Output Summary (Separate from Ground Truth) |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| `healthy_baseline` | 60 | 60 | 60 | 0 | 0 | 59 | 129.09 / 596.84 | `active`, risk `60.73`, NAMUR `O` (25-sample narrow warmup) |
| `load_transition` | 60 | 60 | 60 | 0 | 0 | 59 | 104.72 / 140.70 | `active`, risk `98.60`, NAMUR `F` |
| `rpm_transition` | 60 | 60 | 60 | 0 | 0 | 59 | 99.11 / 129.19 | `active`, risk `80.21`, NAMUR `F` |
| `bearing_fault` (`inner_race`) | 60 | 60 | 60 | 0 | 0 | 59 | 106.84 / 210.41 | `active`, risk `97.84`, NAMUR `F` |
| `multi_machine` (3 machines) | 180 | 180 | 180 | 0 | 0 | 177 | 226.62 / 1298.14 | Healthy `M (52.15)`, Fault `F (95.22)`, Load `F (98.11)` |
| `sensor_disconnect` | 45 | 45 | 45 | 0 | 0 | 44 | 108.48 / 162.03 | `active`, risk `9.85`, NAMUR `N` (15 packets omitted during disconnect) |
| `combined_robustness` (3 machines) | 180 | 180 | 171 | 9 | 0 | 177 | 220.57 / 1041.07 | Fault `F (97.96)`, `non_finite` (`9` rejected `422`), Load `F (96.26)` |

![Healthy vs Faulted Signal Traces](phase6_figures/healthy_vs_faulted_traces.svg)
![Load Transition and Disconnect Timeline](phase6_figures/load_and_disconnect_timeline.svg)
![Scenario Packet Accounting](phase6_figures/scenario_packet_accounting.svg)

---

## 4. Multi-Machine Performance Matrix (1, 3, 5 Machines × 1–30 Hz)

| Machines | Target Hz | Generated | Accepted | Rejected | Errors | Accepted pps | Queue HWM | Avg / p95 Latency (ms) | CPU (% 1 core) | RSS (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 1 | 1 Hz | 2 | 2 | 0 | 0 | 1.00 | 1 | 53.32 / 66.06 | 145.8% | 530.58 |
| 1 | 5 Hz | 10 | 10 | 0 | 0 | 4.96 | 1 | 65.78 / 109.87 | 144.5% | 533.02 |
| 1 | 10 Hz | 20 | 20 | 0 | 0 | 9.07 | 2 | 82.61 / 281.35 | 144.1% | 535.83 |
| 1 | 20 Hz | 30 | 30 | 0 | 0 | 7.21 | 3 | 138.59 / 367.15 | 129.0% | 542.77 |
| 1 | 30 Hz | 45 | 45 | 0 | 0 | 10.55 | 2 | 94.70 / 96.74 | 130.3% | 550.08 |
| 3 | 1 Hz | 3 | 3 | 0 | 0 | 1.49 | 2 | 92.99 / 110.75 | 146.6% | 552.89 |
| 3 | 5 Hz | 9 | 9 | 0 | 0 | 3.94 | 4 | 301.04 / 994.04 | 146.9% | 556.64 |
| 3 | 10 Hz | 21 | 21 | 0 | 0 | 3.09 | 6 | 304.93 / 170.04 | 119.5% | 659.02 |
| 3 | 20 Hz | 30 | 30 | 0 | 0 | 19.68 | 3 | 83.01 / 251.02 | 122.1% | 659.02 |
| 3 | 30 Hz | 45 | 45 | 0 | 0 | **29.40** | 4 | 88.07 / 317.53 | 122.5% | 659.02 |
| 5 | 1 Hz | 5 | 5 | 0 | 0 | 2.48 | 4 | 62.89 / 66.92 | 69.1% | 659.02 |
| 5 | 5 Hz | 10 | 10 | 0 | 0 | 4.95 | 3 | 86.54 / 145.72 | 66.4% | 659.02 |
| 5 | 10 Hz | 20 | 20 | 0 | 0 | 9.94 | 5 | 45.44 / 90.01 | 73.6% | 659.02 |
| 5 | 20 Hz | 30 | 30 | 0 | 0 | 19.83 | 4 | 77.34 / 150.81 | 87.9% | 659.02 |
| 5 | 30 Hz | 45 | 45 | 0 | 0 | **29.49** | 5 | 64.83 / 123.50 | 99.1% | 659.02 |

![Virtual Lab Throughput Scaling](phase6_figures/vlab_throughput_scaling.svg)

---

## 5. Limitations & Confirmation

- **Model & Thresholds Unchanged:** Production `PartIsolationForest` parameters, NAMUR thresholds (`35/55/80`), EMA alpha (`0.25`), and `/api/ingest` validation rules were **not** modified.
- **Single-Stream 30 Hz Ceiling:** A single virtual machine reaches `10.55 pps` under `realtime=True` alongside `SimulatorConnector`, whereas 3 and 5 concurrent machines reach `29.40–29.49 pps` thanks to Phase 5 per-machine locking.
- **Hardware:** Software-only validation; physical accelerometer integration remains unvalidated.
