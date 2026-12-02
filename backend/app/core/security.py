"""
app/core/security.py — JWT creation/validation, password hashing.
Roles: operator, engineer, admin.
"""
import hashlib
import hmac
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
        computed = hashlib.sha256(f"{salt}{password}".encode()).hexdigest()
        return hmac.compare_digest(computed, h)
    except Exception:
        return False


# ── JWT ───────────────────────────────────────────────────────────────────────

_WEAK_SECRETS = {"", "CHANGE-ME-IN-DOT-ENV", "change-me-32-chars-or-more", "secret", "changeme"}


def validate_jwt_secret_strength() -> None:
    """Reject missing, placeholder, or <32-byte JWT secrets when FORGE_REQUIRE_AUTH=1."""
    import os
    if os.getenv("FORGE_REQUIRE_AUTH", "0").strip() != "1":
        return
    sk = settings.secret_key.strip()
    if sk in _WEAK_SECRETS or len(sk.encode("utf-8")) < 32:
        raise RuntimeError(
            "FORGE_REQUIRE_AUTH=1 requires a non-default SECRET_KEY of at least 32 bytes."
        )


def create_token(username: str, role: Role) -> str:
    validate_jwt_secret_strength()
    payload = {
        "sub": username,
        "role": role,
        "iat": time.time(),
        "exp": time.time() + settings.jwt_expire_hours * 3600,
    }
    return jwt.encode(payload, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    """Raises jwt.exceptions.* on invalid/expired token."""
    validate_jwt_secret_strength()
    return jwt.decode(
        token,
        settings.secret_key,
        algorithms=[settings.jwt_algorithm],
    )


def require_auth_if_enabled(request_or_token=None):
    """FastAPI dependency: enforce Bearer JWT when FORGE_REQUIRE_AUTH=1."""
    import os
    from fastapi import Header, HTTPException, status

    def _dep(authorization: str | None = Header(default=None)) -> dict | None:
        if os.getenv("FORGE_REQUIRE_AUTH", "0").strip() != "1":
            return None
        if not authorization or not authorization.lower().startswith("bearer "):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Missing Bearer token (FORGE_REQUIRE_AUTH=1)",
            )
        token = authorization.split(" ", 1)[1].strip()
        try:
            return decode_token(token)
        except Exception:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or expired Bearer token",
            )

    return _dep


auth_guard = require_auth_if_enabled()
