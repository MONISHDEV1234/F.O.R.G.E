# FORGE ML Extras — Phase 16: Security Closure Report

**Date:** 2026-12-02  
**Status:** `PASS` *(Software security controls verified; not a formal security certification.)*

---

## 1. Security Closure Verification

1. **Demo User Seeding (`SEC-04`):** `_seed_users()` in [main.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/app/main.py) is disabled by default and requires explicit `FORGE_DEV_DEMO_MODE=1`.
2. **JWT Secret Strength Policy:** `validate_jwt_secret_strength()` in [security.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/app/core/security.py) rejects missing, placeholder (`CHANGE-ME-IN-DOT-ENV`, `change-me-32-chars-or-more`), or `<32`-byte `SECRET_KEY` values whenever `FORGE_REQUIRE_AUTH=1` (checked at startup `lifespan`, `create_token()`, and `decode_token()`).
3. **Brute-Force Rate Limiting:** `POST /api/auth/login` in [auth.py](file:///home/dark/Documents/FORGE/forge-ml-extras/backend/app/api/auth.py) enforces a sliding-window limit (`10` attempts per `60 s` per `(client_host, username)`), returning `HTTP 429` when exceeded and generic `401 Invalid username or password` without leaking credentials.
4. **Protected Routes (`SEC-05`):** When `FORGE_REQUIRE_AUTH=1`, `/api/machines`, `/api/parts`, `/api/alerts`, `/api/history`, and `/api/admin` enforce Bearer JWT via `auth_guard`; `/api/ingest` enforces `X-Device-Key`; `/health` remains unauthenticated for liveness probes.
5. **Warning Resolution:** Replaced the weak 20-byte test secret in `test_phase14_security.py` with a 32+ byte secret, eliminating both `InsecureKeyLengthWarning` warnings.
6. **Regression Verification:** `backend/venv/bin/pytest -q backend/tests/test_phase14_security.py` → **`10 passed, 0 warnings`**.
