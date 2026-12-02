# FORGE ML Extras — Final Completion Program Plan (Phases 10–15)

**Date:** 2026-12-02  
**Project Directory:** `/home/dark/Documents/FORGE/forge-ml-extras`  
**Scope:** Software-only completion, validation, integration, deployment readiness, security audit, and final review package.

---

## 1. Current Project Status (Phases 1–9 Complete)

| Phase | Scope | Status | Verdict |
|---|---|---|---|
| Phase 1 | Final Model Validation & Audit (HUST + local llama.cpp) | Complete | `CONDITIONAL PASS` |
| Phase 2 | Independent Model Validation (cross-load, AI4I, baseline sweep) | Complete | `CONDITIONAL PASS` |
| Phase 3 | Safety Hardening (reject non-finite inputs, LLM health probing) | Complete | `PASS` |
| Phase 4 | Independent Dataset & Real-Time Integration Validation | Complete | `CONDITIONAL PASS` |
| Phase 5 | Software-Only Performance Optimisation (per-machine lock, fast IF `tree.apply`) | Complete | `PASS` |
| Phase 6 | Virtual Sensor Laboratory (`backend/app/virtual_lab/`) | Complete | `PASS` |
| Phase 7 | Fault Detection & System Robustness Validation | Complete | `CONDITIONAL PASS` |
| Phase 8 | Operating-Condition-Aware Anomaly Detection (root-cause & ablation; retained code) | Complete | `CONDITIONAL PASS` |
| Phase 9 | Signal and Feature Validation (reproducibility, 30-point grid, envelope) | Complete | `CONDITIONAL PASS` |

**Current Baseline:** `123 passed, 5 warnings` (`backend/venv/bin/pytest -q backend/tests`).

---

## 2. Remaining Work, Dependencies & Sequential Execution Order

1. **Phase 10 — Synthetic Signal Reproducibility** (`backend/app/virtual_lab/`)
   - *Dependency:* Phase 9 root cause (`self._phases` and broadband noise coupled to `config.seed`).
   - *Work:* Add independent `noise_seed`, `phase_seed`, and `fault_seed` (with `FaultConfig.seed` + impulse timing/amplitude streams) while preserving full backward compatibility with `config.seed` and existing CLI scenarios. Re-run Phase 9 cross-seed, 5-RPM × 6-load, and 7-fault experiments, plus deterministic regression tests.
   - *Deliverables:* `reports/phase10_design.md`, `reports/phase10_validation.md`, `reports/phase10_validation.json`, `reports/phase10_figures/`.

2. **Phase 11 — Evidence-Based Detection Improvements**
   - *Dependency:* Phase 10 reproducible signal generator + Phases 7–9 evidence.
   - *Work:* Evaluate offline operating-condition-conditioned references, feature normalization, and out-of-envelope detection without contaminating baselines or hiding raw scores/EMA/NAMUR. Implement only if a safe, verified improvement is demonstrated; otherwise retain existing production scoring and document why.
   - *Deliverables:* `reports/phase11_design.md`, `reports/phase11_validation.md`, `reports/phase11_validation.json`, `reports/phase11_figures/`.

3. **Phase 12 — Complete System Integration**
   - *Dependency:* Phases 10–11 complete.
   - *Work:* End-to-end integration validation across all 12 required scenarios (A–L: healthy, bearing fault, 3-machine mixed, 5-machine independent faults, healthy load transition, disconnect/reconnect, machine restart, backend restart, DB recovery, LLM unavailable/available, simultaneous alerts) through real FastAPI/SQLite/WebSocket/Virtual Lab interfaces.
   - *Deliverables:* `reports/phase12_integration.md`, `reports/phase12_integration.json`, `reports/phase12_figures/`.

4. **Phase 13 — Deployment and Observability Readiness**
   - *Dependency:* Phase 12 integration verified.
   - *Work:* Audit startup/shutdown, `.env`/config validation, DB lifecycle, health endpoints, structured logging, bounded queues, and error handling. Implement safe improvements if needed; update deployment/installation/troubleshooting/backup/LLM docs and `.env.example`; add automated tests.
   - *Deliverables:* `reports/phase13_deployment.md`, updated docs & config examples.

5. **Phase 14 — Security and Reliability Audit**
   - *Dependency:* Phase 13 deployment & observability verified.
   - *Work:* Audit and test malformed/oversized requests, NaN/Inf, invalid timestamps, excessive channels, duplicates/OOO, concurrency, DB lock contention, backend restart, LLM unavailability/unexpected output/prompt injection, secrets/CORS/SQL/logging. Fix confirmed issues and build a risk register + regression tests.
   - *Deliverables:* `reports/phase14_security_audit.md`, `reports/phase14_security_audit.json`, regression tests.

6. **Phase 15 — Final Validation & Release Candidate + Final Project Review**
   - *Dependency:* Phases 10–14 complete and green.
   - *Work:* Re-run full pytest suite, Virtual Lab scenarios, performance matrix (1/3/5 machines × 1/5/10/20/30 Hz with CPU/RSS/queue/latency/persistence), fault validation, DB/lifecycle checks, update `README.md`, and compile the final review package (`final_validation.md/.json`, `final_review_summary.md`, `final_risk_register.md`, `final_performance_summary.md`, `final_test_summary.md`, `reports/final_figures/`).

---

## 3. Epistemic & Safety Rules

- Software-only validation: no claims of physical CNC/accelerometer/industrial certification.
- Preserve all Phase 1–9 reports, backward compatibility, machine/session isolation, and existing test coverage.
- Run `backend/venv/bin/pytest -q backend/tests` after each significant implementation phase.
