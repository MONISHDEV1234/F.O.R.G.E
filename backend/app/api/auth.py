"""api/auth.py — JWT authentication endpoint with sliding-window brute-force rate limiting."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from app.core.db import execute, fetchall, fetchone
from app.core.security import (
    VALID_ROLES,
    admin_guard,
    auth_enabled,
    auth_guard,
    create_token,
    hash_password,
    needs_rehash,
    verify_password,
)

router = APIRouter()

_RATE_LOCK = threading.Lock()
_LOGIN_ATTEMPTS: dict[str, deque[float]] = defaultdict(deque)
_MAX_ATTEMPTS = 10
_WINDOW_S = 60.0


def _check_rate_limit(key: str) -> None:
    now = time.monotonic()
    with _RATE_LOCK:
        dq = _LOGIN_ATTEMPTS[key]
        while dq and (now - dq[0]) > _WINDOW_S:
            dq.popleft()
        if len(dq) >= _MAX_ATTEMPTS:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many login attempts; please try again later.",
            )
        dq.append(now)


def reset_login_rate_limiter() -> None:
    """Helper for tests to clear sliding-window login counters."""
    with _RATE_LOCK:
        _LOGIN_ATTEMPTS.clear()


class LoginRequest(BaseModel):
    username: str
    password: str


@router.post("/login", summary="Authenticate user and issue JWT")
def login(req: LoginRequest, request: Request) -> dict:
    client_host = request.client.host if request.client else "unknown"
    _check_rate_limit(f"{client_host}:{req.username}")
    row = fetchone("SELECT username, password_hash, role FROM users WHERE username = ?", (req.username,))
    if row is None or not verify_password(req.password, row["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )
    if needs_rehash(row["password_hash"]):
        # Transparently upgrade legacy SHA-256 hashes to PBKDF2 on successful login.
        execute(
            "UPDATE users SET password_hash = ? WHERE username = ?",
            (hash_password(req.password), row["username"]),
            commit=True,
        )
    token = create_token(row["username"], row["role"])
    return {"access_token": token, "token_type": "bearer", "role": row["role"], "username": row["username"]}


@router.get("/config", summary="Public: whether the UI must log in")
def auth_config() -> dict:
    return {"auth_required": auth_enabled(), "roles": list(VALID_ROLES)}


@router.get("/me", summary="Current user (null when auth is disabled)")
def me(claims: dict | None = Depends(auth_guard)) -> dict:
    if claims is None:
        return {"auth_required": False, "username": None, "role": "admin"}
    return {"auth_required": True, "username": claims.get("sub"), "role": claims.get("role")}


# ── User management (admin) ──────────────────────────────────────────────────

_USERNAME_PATTERN = r"^[A-Za-z0-9_.\-]{3,32}$"
MIN_PASSWORD_LEN = 8


class CreateUserRequest(BaseModel):
    username: str = Field(pattern=_USERNAME_PATTERN)
    password: str = Field(min_length=MIN_PASSWORD_LEN, max_length=256)
    role: str = "operator"


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str = Field(min_length=MIN_PASSWORD_LEN, max_length=256)


def _validate_role(role: str) -> str:
    if role not in VALID_ROLES:
        raise HTTPException(status_code=422, detail=f"role must be one of {list(VALID_ROLES)}")
    return role


@router.get("/users", summary="List users (admin)", dependencies=[Depends(admin_guard)])
def list_users() -> dict:
    rows = fetchall("SELECT username, role, created_at FROM users ORDER BY username")
    return {"users": [dict(r) for r in rows]}


@router.post("/users", status_code=201, summary="Create a user (admin)", dependencies=[Depends(admin_guard)])
def create_user(req: CreateUserRequest) -> dict:
    role = _validate_role(req.role)
    if fetchone("SELECT 1 FROM users WHERE username = ?", (req.username,)) is not None:
        raise HTTPException(status_code=409, detail=f"User '{req.username}' already exists")
    execute(
        "INSERT INTO users (username, password_hash, role) VALUES (?, ?, ?)",
        (req.username, hash_password(req.password), role),
        commit=True,
    )
    return {"username": req.username, "role": role}


@router.delete("/users/{username}", summary="Delete a user (admin)")
def delete_user(username: str, claims: dict | None = Depends(admin_guard)) -> dict:
    if claims is not None and claims.get("sub") == username:
        raise HTTPException(status_code=400, detail="You cannot delete your own account")
    cur = execute("DELETE FROM users WHERE username = ?", (username,), commit=True)
    if not cur.rowcount:
        raise HTTPException(status_code=404, detail=f"User '{username}' not found")
    return {"deleted": username}


@router.post("/password", summary="Change your own password")
def change_password(req: ChangePasswordRequest, claims: dict | None = Depends(auth_guard)) -> dict:
    if claims is None:
        raise HTTPException(status_code=400, detail="Authentication is disabled (FORGE_REQUIRE_AUTH=0)")
    username = claims.get("sub")
    row = fetchone("SELECT password_hash FROM users WHERE username = ?", (username,))
    if row is None or not verify_password(req.current_password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Current password is incorrect")
    execute(
        "UPDATE users SET password_hash = ? WHERE username = ?",
        (hash_password(req.new_password), username),
        commit=True,
    )
    return {"status": "ok"}
