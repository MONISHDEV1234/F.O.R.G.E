# FORGE ML Extras — Final Risk Register (Phase 16 Closure)

**Date:** 2026-12-02

| ID | Category | Risk / Limitation | Severity | Remediation / Status | Remaining Risk |
|---|---|---|---|---|---|
| `ML-01` | Detection | Continuous load/RPM ramps cause `78.86%–80.91%` `M+` FPR (`gradual_load_shift` across all 6 parts; `rpm_ramp` on `spindle` via `rpm__*` up to `1082.28σ`) | High | Production scoring retained per safety rules; contributors documented in `task2_fp_attribution.json` | High on variable-speed/load machines |
| `ML-02` | Detection | Slow baseline drift (`0.15/min`) causes `53.12%` `M+` FPR on `spindle` (`spindle_vib_rms__*` `5.40–62.31σ`) | Medium | Documented; operator reset or periodic recalibration required | Medium |
| `ML-03` | Hardware | Zero physical CNC, accelerometer, or industrial edge validation | High | Software-only scope separated from physical validation | High until physical pilot |
| `OPS-01` | Scale | Sustained real-time ceiling is `30 Hz` agg (`1×30` or `3×10 Hz`); `50–150 Hz` agg saturates at `37.86–43.82 pps` with bounded-queue backpressure | Medium | Documented in `phase16_performance.md` & `final_performance_summary.md` | Medium for `>40 pps` deployments |
| `OPS-02` | Database | Unbounded `retention_service._downsample_pass()` window scan stalled SQLite at `~1.0 GB` | Medium | **Resolved** (`retention_state` watermark, `idx_tel_inserted_at`, `10k` batches, chunked delete, `PASSIVE` WAL checkpoint); verified in 10-min DB run (`18.16 MB` DB, `5.36 MB` WAL, `0` lock errors) | Low |
| `SEC-01` | Validation | `IngestPacket.ts` allowed `+Infinity` | Medium | **Resolved** (`math.isfinite(self.ts)` in `schemas.py`) | Low |
| `SEC-02` | Network | Wildcard CORS `["*"]` with `allow_credentials=True` | Medium | **Resolved** (`FORGE_CORS_ORIGINS` defaults to localhost) | Low |
| `SEC-03` | Auth | Non-constant-time `==` in `verify_password()` | Low | **Resolved** (`hmac.compare_digest()`) | Low |
| `SEC-04` | Auth | Default seeded demo users in `_seed_users()` | Low | **Resolved** (gated behind `FORGE_DEV_DEMO_MODE=1`, disabled by default) | Low |
| `SEC-05` | Auth | Unauthenticated `/api/machines`, `/api/alerts`, `/api/admin` + weak secret / brute force | Medium | **Resolved** (`POST /api/auth/login` with 10/60s rate limit, `FORGE_REQUIRE_AUTH=1` JWT guard, `>=32`-byte `SECRET_KEY` enforcement) | Low |
