"""Regression tests for backend robustness fixes (thread safety, config, providers, keys)."""

from __future__ import annotations

import io
import json
import threading
import time
import uuid

import numpy as np
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.core.db import execute
from app.ingest import device_keys
from app.ingest.validation import SEEN_TS_LIMIT, ValidationState
from app.main import app
from app.ml.baseline import MachineBaselineEngine
from app.ml.isolation_forest import PartIsolationForest

HEADERS = {"X-Device-Key": "devkey-sim-001"}


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


# ── Ingest validation ─────────────────────────────────────────────────────────

def test_validation_state_is_thread_safe_under_concurrent_packets():
    state = ValidationState()
    errors: list[BaseException] = []
    dup_flags: list[bool] = []
    n_threads, per_thread = 8, 3_000  # > SEEN_TS_LIMIT in total, so trimming runs concurrently

    def worker(k: int) -> None:
        try:
            for i in range(per_thread):
                is_dup, hard, _soft, _flat = state.check(1_000.0 + k * per_thread + i, {"a": float(i % 7)})
                dup_flags.append(is_dup or hard)
        except BaseException as exc:  # pragma: no cover - failure path
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(k,)) for k in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(state.seen_ts) <= SEEN_TS_LIMIT
    assert len(state.seen_ts) == len(state.seen_order)


def test_duplicate_still_detected_after_trimming():
    state = ValidationState()
    for i in range(SEEN_TS_LIMIT + 50):
        state.check(10.0 + i * 0.001, {"a": float(i)})
    latest = 10.0 + (SEEN_TS_LIMIT + 49) * 0.001
    assert state.check(latest, {"a": 1.0})[0] is True


# ── Isolation Forest scoring ──────────────────────────────────────────────────

@pytest.mark.parametrize("n_features", [3, 19, 21])
def test_packed_single_sample_scorer_matches_sklearn(n_features):
    rng = np.random.default_rng(n_features)
    det = PartIsolationForest()
    det.fit(rng.normal(size=(250, n_features)))
    X = np.vstack([rng.normal(size=(60, n_features)), rng.normal(size=(60, n_features)) * 5 + 2])
    X_scaled = (X - det.scaler.mean_) / det.scaler.scale_
    expected = det.model.decision_function(X_scaled)
    got = np.array([det._decision_function_fast(X_scaled[i : i + 1])[0] for i in range(len(X))])
    assert np.allclose(got, expected, atol=1e-12)


# ── Settings wiring ───────────────────────────────────────────────────────────

def test_risk_ema_alpha_setting_controls_smoothing(monkeypatch):
    from app.ml import baseline as bl

    monkeypatch.setattr(settings, "risk_ema_alpha", 0.9)
    assert bl._ema_alpha() == pytest.approx(0.9)
    monkeypatch.setattr(settings, "risk_ema_alpha", 0.1)
    assert bl._ema_alpha() == pytest.approx(0.1)


def test_process_packet_no_longer_builds_summary():
    eng = MachineBaselineEngine()
    out = eng.process_packet("no_summary_m", 1000.0, {"coolant_flow": 12.0}, "collecting")
    assert out is None


# ── Explanation providers ─────────────────────────────────────────────────────

def test_blank_model_name_keeps_llama_cpp_provider_enabled(monkeypatch):
    from app.explain.providers import DEFAULT_LLAMA_MODEL, LlamaServerProvider, configured_provider

    monkeypatch.setenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp")
    monkeypatch.setenv("FORGE_EXPLAIN_MODEL", "")
    provider = configured_provider()
    assert isinstance(provider, LlamaServerProvider)
    assert provider.model == DEFAULT_LLAMA_MODEL


def test_blank_model_name_disables_ollama(monkeypatch):
    from app.explain.providers import configured_provider

    monkeypatch.setenv("FORGE_EXPLAIN_PROVIDER", "ollama")
    monkeypatch.setenv("FORGE_EXPLAIN_MODEL", "")
    assert configured_provider() is None


def test_bad_timeout_value_does_not_crash(monkeypatch):
    from app.explain.providers import configured_provider

    monkeypatch.setenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp")
    monkeypatch.setenv("FORGE_EXPLAIN_TIMEOUT", "fast")
    assert configured_provider() is not None


def test_gemini_request_schema_and_key_header(monkeypatch):
    from app.explain import providers

    captured = {}

    class _Resp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def fake_urlopen(req, timeout=None):
        captured["url"] = req.full_url
        captured["headers"] = {k.lower(): v for k, v in req.header_items()}
        captured["body"] = json.loads(req.data.decode())
        body = {"candidates": [{"content": {"parts": [{"text": "{}"}]}}]}
        return _Resp(json.dumps(body).encode())

    monkeypatch.setattr(settings, "gemini_api_key", "secret-test-key")
    monkeypatch.setattr(providers.urllib.request, "urlopen", fake_urlopen)
    assert providers.gemini_provider({"part": "x"}) == "{}"
    assert "secret-test-key" not in captured["url"]
    assert captured["headers"]["x-goog-api-key"] == "secret-test-key"
    schema = captured["body"]["generationConfig"]["responseSchema"]
    assert "additionalProperties" not in schema
    assert set(schema["required"]) == {"summary", "likely_cause", "recommended_action", "confidence_note"}


# ── Machine type registration ─────────────────────────────────────────────────

def test_ingest_rejects_unknown_machine_type(client):
    r = client.post(
        "/api/ingest",
        json={"machine_id": f"mt_bad_{uuid.uuid4().hex[:8]}", "device_id": "pytest", "ts": time.time(),
              "channels": {"rms": 0.1}, "machine_type": "warp_drive"},
        headers=HEADERS,
    )
    assert r.status_code == 422
    assert "warp_drive" in r.text


def test_ingest_rejects_path_like_machine_type(client):
    r = client.post(
        "/api/ingest",
        json={"machine_id": "mt_path", "device_id": "pytest", "ts": time.time(),
              "channels": {"rms": 0.1}, "machine_type": "../../etc/passwd"},
        headers=HEADERS,
    )
    assert r.status_code == 422


def test_ingest_registers_requested_machine_type(client):
    mid = f"bench_{uuid.uuid4().hex[:8]}"
    r = client.post(
        "/api/ingest",
        json={"machine_id": mid, "device_id": "pytest", "ts": time.time(),
              "channels": {"rms": 0.1, "kurtosis": 3.0}, "machine_type": "hust_bearing"},
        headers=HEADERS,
    )
    assert r.status_code == 200, r.text
    m = client.get(f"/api/machines/{mid}").json()
    assert m["machine_type"] == "hust_bearing"
    assert [p["part_id"] for p in m["parts"]] == ["bearing"]


# ── Device keys ───────────────────────────────────────────────────────────────

def test_revoked_env_device_key_is_not_reenabled(monkeypatch):
    from app.core.db import init_db

    init_db()
    raw = f"devkey-revoked-{uuid.uuid4().hex[:8]}"
    h = device_keys._hash_key(raw)
    execute("INSERT INTO device_keys (key_hash, label, active) VALUES (?, 'old', 0)", (h,), commit=True)
    monkeypatch.setattr(settings, "device_keys", f"{raw}:old")
    device_keys._valid_hashes.discard(h)
    device_keys.load_env_keys()
    assert h not in device_keys._valid_hashes
