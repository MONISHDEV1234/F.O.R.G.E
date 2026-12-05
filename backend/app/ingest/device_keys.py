"""
app/ingest/device_keys.py — X-Device-Key header validation.

Device keys are stored hashed in the DB.  At startup they are pre-loaded from
the DEVICE_KEYS env var so the hot path (every ingest packet) never hits the DB.
Call `load_env_keys()` during lifespan startup.
"""
from __future__ import annotations
import hashlib
import logging
from fastapi import Header, HTTPException, status
from app.core.config import settings
from app.core.db import execute, fetchall

log = logging.getLogger("forge.device_keys")

# In-memory set of valid key hashes (populated at startup + on admin changes)
_valid_hashes: set[str] = set()


def _hash_key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def load_env_keys() -> None:
    """
    Seed device keys from DEVICE_KEYS env var into DB and in-memory cache.
    Idempotent — skips keys already present.
    """
    pairs = settings.parsed_device_keys()
    for raw_key, label in pairs.items():
        h = _hash_key(raw_key)
        existing = execute("SELECT key_hash, active FROM device_keys WHERE key_hash = ?", (h,)).fetchone()
        if not existing:
            execute(
                "INSERT INTO device_keys (key_hash, label, active) VALUES (?, ?, 1)",
                (h, label),
                commit=True,
            )
            log.info("Registered device key '%s'", label)
        elif not existing["active"]:
            # A key revoked in the DB stays revoked even if it is still listed in DEVICE_KEYS.
            log.warning("Device key '%s' is revoked in the database; not enabling it", label)
            continue
        _valid_hashes.add(h)
    log.info("Device key cache loaded: %d key(s)", len(_valid_hashes))


def refresh_cache() -> None:
    """Reload in-memory cache from DB (call after admin key changes)."""
    global _valid_hashes
    rows = fetchall("SELECT key_hash FROM device_keys WHERE active = 1")
    _valid_hashes = {r["key_hash"] for r in rows}


def get_device_key(x_device_key: str = Header(...)) -> str:
    """
    FastAPI dependency.  Raises 401 if the key is missing or invalid.
    Returns the raw key string (the caller can use it to look up labels).
    """
    h = _hash_key(x_device_key)
    if h not in _valid_hashes:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Device-Key",
        )
    return x_device_key
