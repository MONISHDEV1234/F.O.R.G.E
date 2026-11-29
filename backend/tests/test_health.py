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
