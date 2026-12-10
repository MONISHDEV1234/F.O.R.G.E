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
from app.ml import model_store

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
    In-memory detectors do not survive a restart. Restore saved baselines
    (app/ml/model_store.py) where they exist and are still compatible; every
    other machine starts collecting a fresh healthy baseline.
    """
    from app.core.db import fetchall
    from app.ml.baseline import baseline_engine

    rows = fetchall("SELECT machine_id, machine_type, baseline_state FROM machine_registry")
    restored_ids: list[str] = []
    with _lock:
        _cache.clear()
    for row in rows:
        mid, mtype = row["machine_id"], row["machine_type"] or "cnc_mill"
        n = baseline_engine.restore_machine(mid, mtype) if row["baseline_state"] == "active" else 0
        if n > 0:
            restored_ids.append(mid)
            execute("UPDATE machine_registry SET baseline_state='active', baseline_pct=100.0 WHERE machine_id=?", (mid,), commit=True)
        else:
            baseline_engine.reset_machine(mid, mtype)
            execute("UPDATE machine_registry SET baseline_state='collecting', baseline_pct=0.0 WHERE machine_id=?", (mid,), commit=True)
    log.info(
        "Startup: restored saved baselines for %d of %d machines%s",
        len(restored_ids), len(rows), f" ({', '.join(restored_ids[:10])})" if restored_ids else "",
    )


def rename_machine(machine_id: str, display_name: str) -> None:
    with _lock:
        execute("UPDATE machine_registry SET display_name = ? WHERE machine_id = ?", (display_name, machine_id), commit=True)
        if machine_id in _cache:
            _cache[machine_id]["display_name"] = display_name


def relearn_machine(machine_id: str) -> None:
    """Discard the learned baseline so the machine collects a fresh healthy baseline (e.g. after a repair)."""
    from app.ingest.validation import forget as forget_validation
    from app.ml.baseline import baseline_engine
    from app.services import history_service

    row = fetchone("SELECT machine_type FROM machine_registry WHERE machine_id = ?", (machine_id,))
    if row is None:
        raise LookupError(machine_id)
    with _lock:
        _cache.pop(machine_id, None)
        execute(
            "UPDATE machine_registry SET baseline_state = 'collecting', baseline_pct = 0.0 WHERE machine_id = ?",
            (machine_id,),
            commit=True,
        )
    baseline_engine.reset_machine(machine_id, row["machine_type"] or "cnc_mill")
    model_store.delete_machine(machine_id)
    history_service.forget_machine(machine_id)
    forget_validation(machine_id)
    log.info("Machine '%s' baseline reset; collecting a fresh healthy baseline", machine_id)


def delete_machine(machine_id: str, purge_data: bool = False) -> dict:
    """Unregister a machine and drop its in-memory state; optionally delete its stored data."""
    from app.ingest.router import forget_machine as forget_part_map
    from app.ingest.validation import forget as forget_validation
    from app.ml.baseline import baseline_engine
    from app.services import history_service

    if fetchone("SELECT 1 FROM machine_registry WHERE machine_id = ?", (machine_id,)) is None:
        raise LookupError(machine_id)
    deleted: dict[str, int] = {}
    with _lock:
        _cache.pop(machine_id, None)
        execute("DELETE FROM machine_registry WHERE machine_id = ?", (machine_id,), commit=True)
        if purge_data:
            # maintenance_log rows reference alerts; drop them first.
            for table in ("maintenance_log", "alerts", "risk_history", "telemetry_1s", "telemetry"):
                cur = execute(f"DELETE FROM {table} WHERE machine_id = ?", (machine_id,), commit=True)
                deleted[table] = max(cur.rowcount, 0)
    baseline_engine.drop_machine(machine_id)
    model_store.delete_machine(machine_id)
    history_service.forget_machine(machine_id)
    forget_validation(machine_id)
    forget_part_map(machine_id)
    log.info("Deleted machine '%s' (purge_data=%s)", machine_id, purge_data)
    return deleted


def register_twin(machine_id: str, machine_type: str, display_name: str) -> None:
    """Register a machine created as a simulated digital twin."""
    with _lock:
        _load_or_create(machine_id, machine_type)
        execute(
            "UPDATE machine_registry SET display_name = ?, simulated_twin = 1 WHERE machine_id = ?",
            (display_name, machine_id),
            commit=True,
        )
        _cache.pop(machine_id, None)


def list_twins() -> list[dict]:
    from app.core.db import fetchall
    return [dict(r) for r in fetchall("SELECT machine_id, machine_type FROM machine_registry WHERE simulated_twin = 1")]


def is_twin(machine_id: str) -> bool:
    row = fetchone("SELECT simulated_twin FROM machine_registry WHERE machine_id = ?", (machine_id,))
    return bool(row and row["simulated_twin"])
