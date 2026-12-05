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


def get_machine_state(machine_id: str, machine_type: str = "cnc_mill") -> dict:
    """Return cached machine state; machine_type is only used when auto-registering."""
    with _lock:
        if machine_id not in _cache:
            _cache[machine_id] = _load_or_create(machine_id, machine_type)
        return _cache[machine_id].copy()


def record_ingest(
    machine_id: str,
    ts: float | None = None,
    channels: dict[str, float] | None = None,
) -> dict:
    """
    Called once per accepted ingest packet.
    Advances baseline_pct during 'collecting' phase, fits per-part Isolation
    Forests when warmup completes, and scores live packets once active.
    """
    from app.ml.baseline import baseline_engine

    with _lock:
        if machine_id not in _cache:
            _cache[machine_id] = _load_or_create(machine_id)

        state = _cache[machine_id]
        prev_state = state["baseline_state"]
        machine_type = state.get("machine_type", "cnc_mill")

        if prev_state == "collecting":
            count = state.get("_sample_count", 0) + 1
            state["_sample_count"] = count
            pct = min(100.0, count / settings.baseline_warmup_samples * 100.0)
            state["baseline_pct"] = pct

            if pct >= 100.0:
                state["baseline_state"] = "trained"
                log.info("Machine '%s' baseline collection complete — fitting models", machine_id)

            if count % 10 == 0 or state["baseline_state"] == "trained":
                execute(
                    "UPDATE machine_registry SET baseline_state=?, baseline_pct=? WHERE machine_id=?",
                    (state["baseline_state"], state["baseline_pct"], machine_id),
                    commit=True,
                )

        current_state = state["baseline_state"]
        result = state.copy()

    # Feed ML pipeline outside _lock so ML lock order is independent
    if ts is not None and channels is not None:
        baseline_engine.process_packet(
            machine_id=machine_id,
            ts=ts,
            channels=channels,
            baseline_state=prev_state,
            machine_type=machine_type,
        )

    # Retry while trained: some parts may need additional healthy windows.
    if current_state == "trained":
        if baseline_engine.fit_machine_baselines(machine_id, machine_type):
            set_machine_active(machine_id)
            result["baseline_state"] = "active"

    return result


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

def reset_baselines_after_restart() -> None:
    """
    In-memory ML detectors do not survive a backend restart.
    Reset registered machines so they collect a fresh healthy baseline.
    """
    from app.core.db import fetchall
    from app.ml.baseline import baseline_engine

    rows = fetchall("SELECT machine_id, machine_type FROM machine_registry")

    # Clear health cache and persisted baseline progress.
    with _lock:
        _cache.clear()
        execute(
            "UPDATE machine_registry SET baseline_state='collecting', baseline_pct=0.0",
            commit=True,
        )

    # Reset each in-memory model outside the health-service lock.
    for row in rows:
        baseline_engine.reset_machine(
            row["machine_id"],
            row["machine_type"] or "cnc_mill",
        )

    log.info(
        "Reset baseline state for %d registered machines after backend restart",
        len(rows),
    )
