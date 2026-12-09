"""Auth: PBKDF2 hashing, legacy upgrade, role guards, SSE query token, user management, CLI."""

from __future__ import annotations

import hashlib
import io
import uuid

import pytest
from fastapi.testclient import TestClient

from app.api.auth import reset_login_rate_limiter
from app.core.config import settings
from app.core.db import execute, fetchone, init_db
from app.core.security import create_token, hash_password, needs_rehash, verify_password
from app.main import app

STRONG_SECRET = "auth-roles-test-secret-key-at-least-32-bytes"


@pytest.fixture
def secured(monkeypatch):
    reset_login_rate_limiter()
    monkeypatch.setattr(settings, "secret_key", STRONG_SECRET)
    monkeypatch.setenv("FORGE_REQUIRE_AUTH", "1")
    monkeypatch.setenv("FORGE_DEV_DEMO_MODE", "1")
    with TestClient(app) as client:
        yield client


def _hdr(role: str, user: str | None = None) -> dict:
    return {"Authorization": f"Bearer {create_token(user or role, role)}"}


# ── Hashing ───────────────────────────────────────────────────────────────────

def test_new_hashes_are_pbkdf2_and_verify():
    h = hash_password("correct horse")
    assert h.startswith("pbkdf2_sha256$")
    assert verify_password("correct horse", h)
    assert not verify_password("wrong", h)
    assert not needs_rehash(h)


def test_legacy_sha256_hash_still_verifies_and_needs_rehash():
    legacy = "abcd1234:" + hashlib.sha256(b"abcd1234hunter22").hexdigest()
    assert verify_password("hunter22", legacy)
    assert not verify_password("hunter23", legacy)
    assert needs_rehash(legacy)


def test_login_upgrades_legacy_hash(secured):
    user = f"legacy_{uuid.uuid4().hex[:6]}"
    legacy = "s4lt:" + hashlib.sha256(b"s4ltpassw0rd!").hexdigest()
    execute("INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'operator')", (user, legacy), commit=True)
    r = secured.post("/api/auth/login", json={"username": user, "password": "passw0rd!"})
    assert r.status_code == 200
    assert r.json()["username"] == user
    stored = fetchone("SELECT password_hash FROM users WHERE username = ?", (user,))["password_hash"]
    assert stored.startswith("pbkdf2_sha256$")
    assert verify_password("passw0rd!", stored)


# ── Public config / me ───────────────────────────────────────────────────────

def test_auth_config_is_public(secured):
    r = secured.get("/api/auth/config")
    assert r.status_code == 200
    assert r.json()["auth_required"] is True


def test_auth_config_when_disabled(monkeypatch):
    monkeypatch.setenv("FORGE_REQUIRE_AUTH", "0")
    with TestClient(app) as c:
        assert c.get("/api/auth/config").json()["auth_required"] is False
        assert c.get("/api/auth/me").json()["username"] is None


def test_me_returns_identity(secured):
    r = secured.get("/api/auth/me", headers=_hdr("engineer", "eng1"))
    assert r.json() == {"auth_required": True, "username": "eng1", "role": "engineer"}
    assert secured.get("/api/auth/me").status_code == 401


# ── Role guards ───────────────────────────────────────────────────────────────

def test_scenario_controls_require_engineer(secured):
    assert secured.post("/api/stream/replay/stop").status_code == 401
    assert secured.post("/api/stream/replay/stop", headers=_hdr("operator")).status_code == 403
    assert secured.post("/api/stream/replay/stop", headers=_hdr("engineer")).status_code == 200
    assert secured.post("/api/stream/scenario/coolant_loss", headers=_hdr("operator")).status_code == 403
    assert secured.post("/api/stream/scenario/coolant_loss", headers=_hdr("admin")).status_code == 200
    secured.post("/api/stream/replay/stop", headers=_hdr("admin"))


def test_admin_simulator_requires_engineer(secured):
    assert secured.post("/api/admin/simulator/clear", headers=_hdr("operator")).status_code == 403
    assert secured.post("/api/admin/simulator/clear", headers=_hdr("engineer")).status_code == 200


def test_read_endpoints_allow_operator(secured):
    for path in ("/api/machines", "/api/alerts", "/api/stream/scenarios", "/api/ingest/status"):
        assert secured.get(path).status_code == 401, path
        assert secured.get(path, headers=_hdr("operator")).status_code == 200, path


def test_sse_accepts_query_token_only_when_valid(secured):
    machine = f"sse_{uuid.uuid4().hex[:6]}"
    execute("INSERT INTO machine_registry (machine_id) VALUES (?)", (machine,), commit=True)
    assert secured.get(f"/api/stream/{machine}").status_code == 401
    assert secured.get(f"/api/stream/{machine}?access_token=garbage").status_code == 401
    tok = create_token("operator", "operator")
    with secured.stream("GET", f"/api/stream/{machine}?access_token={tok}") as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")


def test_query_token_not_accepted_on_regular_endpoints(secured):
    tok = create_token("admin", "admin")
    assert secured.get(f"/api/machines?access_token={tok}").status_code == 401


def test_forged_role_token_rejected(secured):
    import jwt

    forged = jwt.encode({"sub": "x", "role": "admin", "exp": 9_999_999_999}, "wrong-secret-wrong-secret-wrong!", algorithm="HS256")
    r = secured.post("/api/stream/replay/stop", headers={"Authorization": f"Bearer {forged}"})
    assert r.status_code == 401


# ── User management API ───────────────────────────────────────────────────────

def test_user_management_admin_only(secured):
    name = f"u_{uuid.uuid4().hex[:6]}"
    body = {"username": name, "password": "longenough1", "role": "engineer"}
    assert secured.post("/api/auth/users", json=body, headers=_hdr("engineer")).status_code == 403
    r = secured.post("/api/auth/users", json=body, headers=_hdr("admin"))
    assert r.status_code == 201
    assert secured.post("/api/auth/users", json=body, headers=_hdr("admin")).status_code == 409
    users = secured.get("/api/auth/users", headers=_hdr("admin")).json()["users"]
    assert any(u["username"] == name and u["role"] == "engineer" for u in users)
    assert all("password_hash" not in u for u in users)

    login = secured.post("/api/auth/login", json={"username": name, "password": "longenough1"})
    assert login.status_code == 200 and login.json()["role"] == "engineer"

    assert secured.delete(f"/api/auth/users/{name}", headers=_hdr("admin", "boss")).status_code == 200
    assert secured.delete(f"/api/auth/users/{name}", headers=_hdr("admin", "boss")).status_code == 404


def test_user_creation_validates_input(secured):
    h = _hdr("admin")
    assert secured.post("/api/auth/users", json={"username": "ok_name", "password": "short", "role": "operator"}, headers=h).status_code == 422
    assert secured.post("/api/auth/users", json={"username": "x", "password": "longenough1"}, headers=h).status_code == 422
    assert secured.post("/api/auth/users", json={"username": "ok_name2", "password": "longenough1", "role": "god"}, headers=h).status_code == 422


def test_admin_cannot_delete_self(secured):
    assert secured.delete("/api/auth/users/admin", headers=_hdr("admin", "admin")).status_code == 400


def test_change_own_password(secured):
    name = f"pw_{uuid.uuid4().hex[:6]}"
    execute("INSERT INTO users (username, password_hash, role) VALUES (?, ?, 'operator')", (name, hash_password("firstpass1")), commit=True)
    h = _hdr("operator", name)
    assert secured.post("/api/auth/password", json={"current_password": "nope", "new_password": "secondpass2"}, headers=h).status_code == 401
    assert secured.post("/api/auth/password", json={"current_password": "firstpass1", "new_password": "secondpass2"}, headers=h).status_code == 200
    assert secured.post("/api/auth/login", json={"username": name, "password": "secondpass2"}).status_code == 200


# ── CLI ───────────────────────────────────────────────────────────────────────

def test_manage_cli_create_list_delete(monkeypatch, capsys):
    from app import manage

    init_db()
    name = f"cli_{uuid.uuid4().hex[:6]}"
    monkeypatch.setattr("sys.stdin", io.StringIO("clipassword1\n"))
    assert manage.main(["create-user", name, "--role", "admin", "--password-stdin"]) == 0
    row = fetchone("SELECT role, password_hash FROM users WHERE username = ?", (name,))
    assert row["role"] == "admin" and verify_password("clipassword1", row["password_hash"])

    manage.main(["list-users"])
    assert name in capsys.readouterr().out

    monkeypatch.setattr("sys.stdin", io.StringIO("short\n"))
    with pytest.raises(SystemExit):
        manage.main(["set-password", name, "--password-stdin"])

    assert manage.main(["delete-user", name]) == 0
    assert fetchone("SELECT 1 FROM users WHERE username = ?", (name,)) is None
