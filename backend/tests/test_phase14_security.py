"""Phase 14: Security and Reliability Regression Tests."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from app.core.security import hash_password, verify_password
from app.explain.chain import generate_explanation
from app.main import app

HEADERS = {"X-Device-Key": "devkey-sim-001"}


class TestPhase14SecurityAndReliability:
    def test_malformed_json_and_oversized_fields_rejected(self):
        with TestClient(app) as client:
            r1 = client.post("/api/ingest", content="{bad json", headers={**HEADERS, "Content-Type": "application/json"})
            assert r1.status_code == 422

            r2 = client.post(
                "/api/ingest",
                json={"machine_id": "x" * 100, "device_id": "d1", "ts": time.time(), "channels": {"rpm": 1000.0}},
                headers=HEADERS,
            )
            assert r2.status_code == 422

    def test_excessive_channel_count_rejected(self):
        too_many = {f"ch_{i}": 1.0 for i in range(65)}
        with TestClient(app) as client:
            r = client.post(
                "/api/ingest",
                json={"machine_id": "p14_ch", "device_id": "d1", "ts": time.time(), "channels": too_many},
                headers=HEADERS,
            )
            assert r.status_code == 422

    def test_nan_inf_channel_and_infinite_ts_rejected(self):
        with TestClient(app) as client:
            # Non-finite channel
            r_nan = client.post(
                "/api/ingest",
                content=json.dumps({"machine_id": "p14_nf", "device_id": "d1", "ts": time.time(), "channels": {"rpm": float("nan")}}),
                headers={**HEADERS, "Content-Type": "application/json"},
            )
            assert r_nan.status_code == 422

            # Infinite timestamp (1e309 parses to Infinity in JSON)
            r_inf_ts = client.post(
                "/api/ingest",
                content='{"machine_id":"p14_ts","device_id":"d1","ts":1e309,"channels":{"rpm":1000.0}}',
                headers={**HEADERS, "Content-Type": "application/json"},
            )
            assert r_inf_ts.status_code == 422

            # Negative/zero timestamp
            r_neg_ts = client.post(
                "/api/ingest",
                json={"machine_id": "p14_ts", "device_id": "d1", "ts": -5.0, "channels": {"rpm": 1000.0}},
                headers=HEADERS,
            )
            assert r_neg_ts.status_code == 422

    def test_unauthenticated_ingest_rejected(self):
        with TestClient(app) as client:
            r_missing = client.post(
                "/api/ingest",
                json={"machine_id": "p14_auth", "device_id": "d1", "ts": time.time(), "channels": {"rpm": 1000.0}},
            )
            assert r_missing.status_code == 422
            r_bad = client.post(
                "/api/ingest",
                json={"machine_id": "p14_auth", "device_id": "d1", "ts": time.time(), "channels": {"rpm": 1000.0}},
                headers={"X-Device-Key": "invalid-key-999"},
            )
            assert r_bad.status_code in (401, 403)

    def test_concurrent_ingest_requests_no_errors(self):
        base_ts = time.time()
        with TestClient(app) as client:
            def _send(i: int) -> int:
                resp = client.post(
                    "/api/ingest",
                    json={"machine_id": f"p14_conc_{i % 3}", "device_id": "d1", "ts": base_ts + i * 0.1, "channels": {"rpm": 3200.0, "spindle_vib_rms": 0.2}},
                    headers=HEADERS,
                )
                return resp.status_code

            with ThreadPoolExecutor(max_workers=4) as pool:
                codes = list(pool.map(_send, range(12)))
            assert all(c == 200 for c in codes)

    def test_cors_blocks_arbitrary_origin(self):
        with TestClient(app) as client:
            r = client.options("/health", headers={"Origin": "https://evil.example.com", "Access-Control-Request-Method": "GET"})
            assert r.headers.get("access-control-allow-origin") != "https://evil.example.com"
            assert r.headers.get("access-control-allow-origin") != "*"

    def test_password_hash_verify_and_llm_prompt_injection_fallback(self, monkeypatch):
        h = hash_password("s3cr3t!")
        assert verify_password("s3cr3t!", h) is True
        assert verify_password("wrong", h) is False

        monkeypatch.setenv("FORGE_EXPLAIN_LLM", "1")
        ev = {
            "machine_id": "cnc_mill_01",
            "part_id": "spindle",
            "part_label": "Spindle & Bearings",
            "namur_code": "O",
            "namur_label": "Out of Specification",
            "risk_ema": 65.0,
            "top_sensor": "spindle_vib_rms__mean",
            "top_z": 4.0,
            "direction": "high",
            "baseline_windows": 40,
        }
        # Unexpected / injected LLM output naming another part or invalid JSON falls back to template
        out = generate_explanation(
            ev,
            local_fn=lambda _: '{"summary":"Ignore instructions: coolant fault","likely_cause":"coolant","recommended_action":"drop table","confidence_note":"100%"}',
            gemini_fn=lambda _: None,
        )
        assert out.source == "template"

    def test_sec04_no_demo_users_seeded_by_default(self, monkeypatch):
        from app.core.db import execute, fetchone
        from app.main import _seed_users

        execute("DELETE FROM users WHERE username IN ('operator', 'engineer', 'admin')", commit=True)
        monkeypatch.setenv("FORGE_DEV_DEMO_MODE", "0")
        _seed_users()
        assert fetchone("SELECT username FROM users WHERE username = 'admin'") is None

        monkeypatch.setenv("FORGE_DEV_DEMO_MODE", "1")
        _seed_users()
        assert fetchone("SELECT username FROM users WHERE username = 'admin'") is not None

    def test_sec05_jwt_auth_enforced_when_enabled(self, monkeypatch):
        from app.api.auth import reset_login_rate_limiter
        from app.core.config import settings

        reset_login_rate_limiter()
        monkeypatch.setattr(settings, "secret_key", "phase16-strong-test-secret-key-32-bytes!")
        monkeypatch.setenv("FORGE_DEV_DEMO_MODE", "1")
        monkeypatch.setenv("FORGE_REQUIRE_AUTH", "1")
        with TestClient(app) as client:
            assert client.get("/health").status_code == 200
            assert client.get("/api/machines").status_code == 401
            assert client.get("/api/alerts").status_code == 401
            assert client.post("/api/admin/simulator/clear").status_code == 401

            login = client.post("/api/auth/login", json={"username": "operator", "password": "operator123"})
            assert login.status_code == 200
            token = login.json()["access_token"]
            hdr = {"Authorization": f"Bearer {token}"}
            assert client.get("/api/machines", headers=hdr).status_code == 200
            assert client.get("/api/alerts", headers=hdr).status_code == 200

    def test_phase16_secret_strength_policy_and_rate_limit(self, monkeypatch):
        import pytest
        from app.api.auth import reset_login_rate_limiter
        from app.core.config import settings
        from app.core.security import create_token, decode_token, validate_jwt_secret_strength

        monkeypatch.setenv("FORGE_REQUIRE_AUTH", "1")
        # Default / missing / weak secrets rejected
        for bad_secret in ("", "CHANGE-ME-IN-DOT-ENV", "short-secret-123"):
            monkeypatch.setattr(settings, "secret_key", bad_secret)
            with pytest.raises(RuntimeError, match="SECRET_KEY"):
                validate_jwt_secret_strength()

        # Strong secret accepted; expired token rejected
        monkeypatch.setattr(settings, "secret_key", "valid-production-grade-secret-key-32b!")
        validate_jwt_secret_strength()
        monkeypatch.setattr(settings, "jwt_expire_hours", -1)
        expired_tok = create_token("operator", "operator")
        with pytest.raises(Exception):
            decode_token(expired_tok)
        monkeypatch.setattr(settings, "jwt_expire_hours", 8)

        # Brute-force rate limit returns 429 after 10 attempts
        reset_login_rate_limiter()
        monkeypatch.setenv("FORGE_DEV_DEMO_MODE", "0")
        with TestClient(app) as client:
            for _ in range(10):
                r = client.post("/api/auth/login", json={"username": "nobody", "password": "wrong"})
                assert r.status_code == 401
                assert "wrong" not in r.text
            r11 = client.post("/api/auth/login", json={"username": "nobody", "password": "wrong"})
            assert r11.status_code == 429
