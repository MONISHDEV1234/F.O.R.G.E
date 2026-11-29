"""
app/core/security.py — JWT creation/validation, password hashing.
Roles: operator, engineer, admin.
"""
import hashlib
import secrets
import time
import logging
from typing import Literal
import jwt
from app.core.config import settings

log = logging.getLogger("forge.security")
Role = Literal["operator", "engineer", "admin"]


# ── Password ──────────────────────────────────────────────────────────────────

def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    h = hashlib.sha256(f"{salt}{password}".encode()).hexdigest()
    return f"{salt}:{h}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt, h = stored.split(":", 1)
        return hashlib.sha256(f"{salt}{password}".encode()).hexdigest() == h
    except Exception:
        return False


# ── JWT ───────────────────────────────────────────────────────────────────────

def create_token(username: str, role: Role) -> str:
    payload = {
        "sub": username,
        "role": role,
        "iat": time.time(),
        "exp": time.time() + settings.jwt_expire_hours * 3600,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    """Raises jwt.exceptions.* on invalid/expired token."""
    return jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.jwt_algorithm],
    )
