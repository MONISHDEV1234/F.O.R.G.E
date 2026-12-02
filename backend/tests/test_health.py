"""
tests/test_health.py — Phase 0 acceptance test: /health returns 200 + "ok".
Run with: pytest from the backend/ directory.
"""
import pytest
from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_health_ok(client):
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["db_ok"] is True
    assert "version" in body
    assert body["version"].startswith("4.")


def test_health_python_version(client):
    """Python must be 3.11+ per the tech stack spec."""
    r = client.get("/health")
    major, minor, *_ = r.json()["python"].split(".")
    assert int(major) == 3
    assert int(minor) >= 11


def _clear_health_probe_cache():
    from app.api import health as health_mod
    with health_mod._probe_lock:
        health_mod._probe_cache.clear()


def test_health_llm_endpoint_reachable(client, monkeypatch):
    import urllib.request
    from app.api import health as health_mod

    _clear_health_probe_cache()
    monkeypatch.setenv("FORGE_EXPLAIN_LLM", "1")
    monkeypatch.setenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp")
    monkeypatch.setenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:8080/v1/chat/completions")

    class _FakeResp:
        status = 200
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    monkeypatch.setattr(urllib.request, "urlopen", lambda req, timeout=0.5: _FakeResp())
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["llm_endpoint_configured"] is True
    assert body["local_llm_reachable"] is True
    assert body["local_llm_loaded"] is True
    assert body["local_llm_status"] == "reachable"


def test_health_llm_endpoint_unreachable(client, monkeypatch):
    import urllib.error
    import urllib.request

    _clear_health_probe_cache()
    monkeypatch.setenv("FORGE_EXPLAIN_LLM", "1")
    monkeypatch.setenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp")
    monkeypatch.setenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:8080/v1/chat/completions")

    def _fail(*args, **kwargs):
        raise urllib.error.URLError("Connection refused")

    monkeypatch.setattr(urllib.request, "urlopen", _fail)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["llm_endpoint_configured"] is True
    assert body["local_llm_reachable"] is False
    assert body["local_llm_loaded"] is False
    assert body["local_llm_status"] == "unreachable"


def test_health_llm_endpoint_timeout(client, monkeypatch):
    import urllib.request

    _clear_health_probe_cache()
    monkeypatch.setenv("FORGE_EXPLAIN_LLM", "1")
    monkeypatch.setenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp")
    monkeypatch.setenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:8080/v1/chat/completions")

    def _timeout(*args, **kwargs):
        raise TimeoutError("timed out")

    monkeypatch.setattr(urllib.request, "urlopen", _timeout)
    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["llm_endpoint_configured"] is True
    assert body["local_llm_reachable"] is False
    assert body["local_llm_loaded"] is False
    assert body["local_llm_status"] == "timeout"


def test_health_llm_endpoint_missing_even_with_model_path(client, monkeypatch):
    from app.core.config import settings

    _clear_health_probe_cache()
    monkeypatch.setattr(settings, "local_llm_model_path", "/fake/model.gguf")
    monkeypatch.setenv("FORGE_EXPLAIN_LLM", "1")
    monkeypatch.setenv("FORGE_EXPLAIN_ENDPOINT", "")

    r = client.get("/health")
    assert r.status_code == 200
    body = r.json()
    assert body["llm_endpoint_configured"] is False
    assert body["local_llm_reachable"] is False
    assert body["local_llm_loaded"] is False
    assert body["local_llm_status"] == "unconfigured"
