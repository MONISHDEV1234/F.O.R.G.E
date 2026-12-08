"""
app/ml/model_store.py — Save and restore fitted per-part baselines across backend restarts.

Before this, every restart discarded all learned baselines and each machine had to
collect a full warmup again before it was monitored. Fitted models for parts trained
from live/simulated ingest are written to MODEL_DIR/<machine_id>/<part_id>.pkl;
replay-fitted parts (HUST, MaFaulDa, AI4I demo scenarios) are temporary and never saved.

Files are Python pickles written by this server only. Never copy model files from
an untrusted source into MODEL_DIR: unpickling runs code.
"""

from __future__ import annotations

import logging
import os
import pickle
import re
import shutil
import tempfile
import time
from pathlib import Path

import numpy as np

log = logging.getLogger("forge.models")

FORMAT_VERSION = 2  # 2 adds per-operating-point baselines; version 1 files still load
_SAFE_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")


def enabled() -> bool:
    return os.getenv("FORGE_PERSIST_MODELS", "1").strip() != "0"


def model_dir() -> Path:
    raw = os.getenv("FORGE_MODEL_DIR", "./data/models")
    p = Path(raw)
    if not p.is_absolute():
        p = Path(__file__).resolve().parents[2] / p
    return p


def _part_path(machine_id: str, part_id: str) -> Path:
    if not (_SAFE_ID.match(machine_id) and _SAFE_ID.match(part_id)):
        raise ValueError(f"unsafe id for model path: {machine_id!r}/{part_id!r}")
    return model_dir() / machine_id / f"{part_id}.pkl"


def _stack(windows: list[np.ndarray]) -> np.ndarray:
    return np.stack(windows, axis=0).astype(np.float32) if windows else np.zeros((0, 0), np.float32)


def save_part(
    machine_id: str,
    machine_type: str,
    part_id: str,
    detector,
    feature_names: list[str],
    train_windows: list[np.ndarray],
    regimes: list[tuple] | None = None,
) -> bool:
    """regimes: [(detector, train_windows, op_lo, op_hi), ...] for operating-point baselines."""
    if not enabled():
        return False
    try:
        path = _part_path(machine_id, part_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": FORMAT_VERSION,
            "machine_type": machine_type,
            "part_id": part_id,
            "feature_names": list(feature_names),
            "detector": detector,
            "train_windows": _stack(train_windows),
            "regimes": [(det, _stack(w), dict(lo), dict(hi)) for det, w, lo, hi in (regimes or [])],
            "saved_at": time.time(),
        }
        # Atomic replace so a crash mid-write never leaves a truncated model behind.
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{part_id}.", suffix=".tmp")
        with os.fdopen(fd, "wb") as fh:
            pickle.dump(payload, fh, protocol=pickle.HIGHEST_PROTOCOL)
        os.replace(tmp, path)
        return True
    except Exception as exc:
        log.warning("Could not save model for %s/%s: %s", machine_id, part_id, exc)
        return False


def load_part(machine_id: str, machine_type: str, part_id: str, expected_features: list[str]) -> dict | None:
    """Return the saved payload, or None if missing, stale or incompatible."""
    if not enabled():
        return None
    try:
        path = _part_path(machine_id, part_id)
    except ValueError:
        return None
    if not path.is_file():
        return None
    try:
        with path.open("rb") as fh:
            payload = pickle.load(fh)  # noqa: S301 - files are written only by this server
    except Exception as exc:
        log.warning("Discarding unreadable model %s: %s", path, exc)
        return None
    if (
        not isinstance(payload, dict)
        or payload.get("version") not in (1, FORMAT_VERSION)
        or payload.get("machine_type") != machine_type
        or list(payload.get("feature_names") or []) != list(expected_features)
        or not getattr(payload.get("detector"), "fitted", False)
    ):
        log.info("Ignoring incompatible saved model %s (config or format changed)", path)
        return None
    return payload


def delete_machine(machine_id: str) -> None:
    try:
        d = model_dir() / machine_id
        if _SAFE_ID.match(machine_id) and d.is_dir():
            shutil.rmtree(d)
    except Exception as exc:
        log.warning("Could not delete saved models for %s: %s", machine_id, exc)


def has_models(machine_id: str) -> bool:
    if not enabled() or not _SAFE_ID.match(machine_id):
        return False
    d = model_dir() / machine_id
    return d.is_dir() and any(d.glob("*.pkl"))
