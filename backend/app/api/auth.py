"""api/auth.py — JWT authentication endpoint with sliding-window brute-force rate limiting."""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from app.core.db import fetchone
from app.core.security import create_token, verify_password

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
    token = create_token(row["username"], row["role"])
    return {"access_token": token, "token_type": "bearer", "role": row["role"]}
