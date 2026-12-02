# FORGE ML Extras — Phase 16: Performance & Queue Accounting Report

**Date:** 2026-12-02  
**Raw Evidence:** [phase16_throughput_bench.json](file:///home/dark/Documents/FORGE/forge-ml-extras/reports/phase16_throughput_bench.json)

---

## 1. Queue & Duration Separation

`VirtualLabRunner.run()` ([runner.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/app/virtual_lab/runner.py)) now separates `generation_duration_s`, `queue_drain_duration_s`, `queue_depth_after_gen`, `final_queue_depth`, and `latency_p50_ms`.

## 2. 60-Second Per-Machine Sustained Benchmark (Post-Retention Fix)

| Machines | Target / Machine | Target Agg | Total Elapsed (s) | Gen (s) | Drain (s) | Q After Gen | Q HWM | Expected | Accepted | Persisted Rows | Errors | Actual Agg pps | Actual / Machine pps | Avg / p50 / p95 / Max (ms) |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 10 Hz | 10 Hz | 60.25 | 60.23 | 0.02 | 0 | 30 | 600 | 600 | 10,800 | 0 | **9.96** | 9.96 | 18.58 / 8.04 / 35.48 / 3202.49 |
| 3 | 10 Hz | 30 Hz | 60.42 | 60.42 | 0.00 | 0 | 77 | 1,800 | 1,800 | 32,400 | 0 | **29.79** | 9.93 | 35.87 / 9.48 / 124.28 / 2799.72 |
| 5 | 10 Hz | 50 Hz | 68.46 | 62.62 | 5.84 | 237 | 256 | 3,000 | 3,000 | 54,000 | 0 | **43.82** | 8.76 | 86.55 / 48.19 / 225.10 / 5118.64 |
| 1 | 30 Hz | 30 Hz | 60.53 | 60.53 | 0.00 | 0 | 47 | 1,800 | 1,800 | 32,400 | 0 | **29.74** | 29.74 | 15.00 / 8.92 / 37.15 / 699.21 |
| 3 | 30 Hz | 90 Hz | 142.63 | 136.08 | 6.56 | 255 | 256 | 5,400 | 5,400 | 97,200 | 0 | **37.86** | 12.62 | 76.21 / 50.95 / 174.73 / 3276.17 |
| 5 | 30 Hz | 150 Hz | 212.56 | 206.69 | 5.87 | 252 | 256 | 9,000 | 9,000 | 162,000 | 0 | **42.34** | 8.47 | 115.03 / 62.86 / 373.63 / 4089.49 |

**Interpretation:**
- **Sustained in real time (`0` backlog):** `1 × 10 Hz` (`9.96 pps`), `3 × 10 Hz` (`29.79 pps` agg), and `1 × 30 Hz` (`29.74 pps`).
- **Backpressure-saturated (`~38–44 pps` ceiling):** `5 × 10 Hz` (`43.82 pps`), `3 × 30 Hz` (`37.86 pps`), and `5 × 30 Hz` (`42.34 pps`). FORGE does **not** sustain `30 Hz` per machine across `3` or `5` machines simultaneously (`90–150 Hz` agg), but bounded-queue backpressure preserves **100% packet accounting (`final_queue_depth == 0`, `0` dropped, `0` errors)**.
