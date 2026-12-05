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
# PBKDF2-HMAC-SHA256 (stdlib, no extra dependency). Stored as
#   pbkdf2_sha256$<iterations>$<salt hex>$<hash hex>
# Legacy rows ("<salt>:<sha256 hex>", one unsalted-iteration SHA-256) still verify
# and are upgraded on the next successful login (see needs_rehash()).

PBKDF2_ITERATIONS = 600_000  # OWASP 2023 recommendation for PBKDF2-HMAC-SHA256
_PBKDF2_PREFIX = "pbkdf2_sha256"


def hash_password(password: str, iterations: int = PBKDF2_ITERATIONS) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations)
    return f"{_PBKDF2_PREFIX}${iterations}${salt.hex()}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        if stored.startswith(_PBKDF2_PREFIX + "$"):
            _, iters, salt_hex, hash_hex = stored.split("$", 3)
            dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), int(iters))
            return hmac.compare_digest(dk.hex(), hash_hex)
        salt, h = stored.split(":", 1)  # legacy format
        computed = hashlib.sha256(f"{salt}{password}".encode()).hexdigest()
        return hmac.compare_digest(computed, h)
    except Exception:
        return False


def needs_rehash(stored: str) -> bool:
    """True for legacy hashes or PBKDF2 hashes below the current iteration count."""
    if not stored.startswith(_PBKDF2_PREFIX + "$"):
        return True
    try:
        return int(stored.split("$", 3)[1]) < PBKDF2_ITERATIONS
    except (IndexError, ValueError):
        return True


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


def auth_enabled() -> bool:
    import os
    return os.getenv("FORGE_REQUIRE_AUTH", "0").strip() == "1"


ROLE_RANK: dict[str, int] = {"operator": 0, "engineer": 1, "admin": 2}
VALID_ROLES: tuple[str, ...] = tuple(ROLE_RANK)


def _claims_from_token(token: str | None) -> dict:
    from fastapi import HTTPException, status

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Missing Bearer token (FORGE_REQUIRE_AUTH=1)",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return decode_token(token)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired Bearer token",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _bearer(authorization: str | None) -> str | None:
    if authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip() or None
    return None


def require_auth_if_enabled(min_role: str = "operator", allow_query_token: bool = False):
    """
    FastAPI dependency factory: enforce a Bearer JWT with at least `min_role`
    when FORGE_REQUIRE_AUTH=1. With auth disabled it allows everything (returns None).

    allow_query_token lets the SSE endpoint accept ?access_token=..., because the
    browser EventSource API cannot send an Authorization header.
    """
    from fastapi import Header, HTTPException, Query, status

    if min_role not in ROLE_RANK:
        raise ValueError(f"Unknown role {min_role!r}")

    def _check(claims: dict) -> dict:
        role = str(claims.get("role", ""))
        if ROLE_RANK.get(role, -1) < ROLE_RANK[min_role]:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Requires role '{min_role}' or higher (you are '{role or 'unknown'}')",
            )
        return claims

    if allow_query_token:
        def _dep_q(
            authorization: str | None = Header(default=None),
            access_token: str | None = Query(default=None, include_in_schema=False),
        ) -> dict | None:
            if not auth_enabled():
                return None
            return _check(_claims_from_token(_bearer(authorization) or access_token))

        return _dep_q

    def _dep(authorization: str | None = Header(default=None)) -> dict | None:
        if not auth_enabled():
            return None
        return _check(_claims_from_token(_bearer(authorization)))

    return _dep


def actor_name(claims: dict | None) -> str:
    """Username to record in audit columns ('local' when authentication is disabled)."""
    return str(claims.get("sub")) if claims and claims.get("sub") else "local"


auth_guard = require_auth_if_enabled()
engineer_guard = require_auth_if_enabled("engineer")
admin_guard = require_auth_if_enabled("admin")
stream_guard = require_auth_if_enabled(allow_query_token=True)
