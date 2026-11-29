"""
app/services/health_service.py — Machine & baseline learning state.

Responsibilities:
- Track per-machine state: collecting | trained | active
- Manage baseline_pct (0-100%) progress toward BASELINE_WARMUP_SAMPLES
- Auto-register unknown machine_ids
- Persist state to machine_registry table
"""
from __future__ import annotations
import json
import logging
import threading
from app.core.config import settings
from app.core.db import execute, fetchone

log = logging.getLogger("forge.health_service")
_lock = threading.Lock()

# In-memory cache: machine_id → {baseline_state, baseline_pct, sample_count}
_cache: dict[str, dict] = {}


def _load_or_create(machine_id: str, machine_type: str = "cnc_mill") -> dict:
    row = fetchone("SELECT * FROM machine_registry WHERE machine_id = ?", (machine_id,))
    if row is None:
        execute(
            """INSERT INTO machine_registry
               (machine_id, machine_type, display_name, baseline_state, baseline_pct)
               VALUES (?, ?, ?, 'collecting', 0.0)""",
            (machine_id, machine_type, machine_id),
            commit=True,
        )
        log.info("Auto-registered new machine '%s' (type: %s) → baseline collecting", machine_id, machine_type)
        row = fetchone("SELECT * FROM machine_registry WHERE machine_id = ?", (machine_id,))
    return dict(row)


def get_machine_state(machine_id: str) -> dict:
    with _lock:
        if machine_id not in _cache:
            _cache[machine_id] = _load_or_create(machine_id)
        return _cache[machine_id].copy()


def record_ingest(machine_id: str) -> dict:
    """
    Called once per accepted ingest packet.
    Advances baseline_pct during 'collecting' phase.
    Returns current machine state dict.
    """
    with _lock:
        if machine_id not in _cache:
            _cache[machine_id] = _load_or_create(machine_id)

        state = _cache[machine_id]

        if state["baseline_state"] == "collecting":
            # Count samples toward warmup target
            count = state.get("_sample_count", 0) + 1
            state["_sample_count"] = count
            pct = min(100.0, count / settings.baseline_warmup_samples * 100.0)
            state["baseline_pct"] = pct

            if pct >= 100.0 and state["baseline_state"] == "collecting":
                state["baseline_state"] = "trained"
                log.info("Machine '%s' baseline collection complete — state: trained", machine_id)

            # Persist every 10 samples to avoid hammering the DB
            if count % 10 == 0 or state["baseline_state"] == "trained":
                execute(
                    "UPDATE machine_registry SET baseline_state=?, baseline_pct=? WHERE machine_id=?",
                    (state["baseline_state"], state["baseline_pct"], machine_id),
                    commit=True,
                )

        return state.copy()


def list_machines() -> list[dict]:
    from app.core.db import fetchall
    return [dict(r) for r in fetchall("SELECT * FROM machine_registry ORDER BY registered_at")]


def set_machine_active(machine_id: str) -> None:
    """Called by ML layer when models are trained and ready."""
    with _lock:
        if machine_id in _cache:
            _cache[machine_id]["baseline_state"] = "active"
        execute(
            "UPDATE machine_registry SET baseline_state='active' WHERE machine_id=?",
            (machine_id,),
            commit=True,
        )
        log.info("Machine '%s' is now active (ML models trained)", machine_id)
