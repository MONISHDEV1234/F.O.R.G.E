"""
app/ingest/router.py — POST /api/ingest  (and GET /api/ingest/status)

This is the single entry point for ALL data sources:
  simulator, edge node, CSV replay, MQTT, manual POST.

Flow:
  1. Validate X-Device-Key
  2. Parse + validate IngestPacket (Pydantic)
  3. Stateful validation (duplicate, OOO, flat-line)
  4. Persist raw telemetry to SQLite
  5. Update machine state (auto-register if needed)
  6. Return IngestResponse

The ML layer reads from SQLite separately; it is not called here.
"""
from __future__ import annotations
import logging
import time
from fastapi import APIRouter, Depends, HTTPException, status
from app.ingest.schemas import IngestPacket, IngestResponse
from app.ingest.device_keys import get_device_key
from app.ingest.validation import validate_packet
from app.services.health_service import get_machine_state, record_ingest
from app.core.db import execute, get_conn
from app.ml.registry import available_machine_types
from app.core.security import auth_guard
from app.services import metrics

log = logging.getLogger("forge.ingest")
router = APIRouter()


def _persist_telemetry(packet: IngestPacket, part_id: str = "unknown") -> None:
    """Write all channels from one packet into the telemetry table."""
    rows = [
        (packet.machine_id, part_id, packet.ts, ch, val)
        for ch, val in packet.channels.items()
    ]
    get_conn().executemany(
        "INSERT INTO telemetry (machine_id, part_id, ts, channel, value) VALUES (?,?,?,?,?)",
        rows,
    )
    get_conn().commit()


def _resolve_part(machine_id: str, channel: str) -> str:
    """
    Map a channel name to a part_id using the machine's JSON config.
    Falls back to 'unknown' if no config is loaded yet.
    Loaded lazily and cached.
    """
    return _part_cache.get((machine_id, channel), "unknown")


# Cache populated lazily when machine configs are loaded
_part_cache: dict[tuple[str, str], str] = {}


def load_part_cache(machine_id: str, machine_type: str = "cnc_mill") -> None:
    """Read config/machines/<type>.json and populate the channel→part lookup."""
    import json
    from pathlib import Path
    config_path = Path(__file__).parent.parent.parent / "config" / "machines" / f"{machine_type}.json"
    if not config_path.exists():
        return
    try:
        cfg = json.loads(config_path.read_text())
        for part in cfg.get("parts", []):
            for sensor in part.get("sensors", []):
                _part_cache[(machine_id, sensor)] = part["id"]
    except Exception as e:
        log.warning("Could not load part config for %s: %s", machine_type, e)


@router.post(
    "/api/ingest",
    response_model=IngestResponse,
    summary="Ingest a telemetry packet from any data source",
)
def ingest(
    packet: IngestPacket,
    _key: str = Depends(get_device_key),
) -> IngestResponse:
    t0 = time.monotonic()

    # ── Stateful validation ────────────────────────────────────────────────────
    is_dup, is_hard_ooo, is_soft_ooo, flatlined = validate_packet(
        packet.machine_id, packet.ts, packet.channels
    )

    if is_dup:
        metrics.count_ingest("duplicate")
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate timestamp {packet.ts} for machine {packet.machine_id}",
        )
    if is_hard_ooo:
        metrics.count_ingest("out_of_order")
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Timestamp {packet.ts} is too far out of order for machine {packet.machine_id}",
        )

    # ── Auto-register machine + load part map ─────────────────────────────────
    if packet.machine_type is not None and packet.machine_type not in available_machine_types():
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Unknown machine_type '{packet.machine_type}'. Known: {available_machine_types()}",
        )
    machine_state = get_machine_state(packet.machine_id, packet.machine_type or "cnc_mill")
    if machine_state["machine_id"] not in _part_cache_machines:
        load_part_cache(packet.machine_id, machine_state.get("machine_type", "cnc_mill"))
        _part_cache_machines.add(packet.machine_id)

    # ── Persist telemetry ─────────────────────────────────────────────────────
    # Group channels by part for efficient storage
    rows = [
        (packet.machine_id, _resolve_part(packet.machine_id, ch), packet.ts, ch, val)
        for ch, val in packet.channels.items()
    ]
    conn = get_conn()
    conn.executemany(
        "INSERT INTO telemetry (machine_id, part_id, ts, channel, value) VALUES (?,?,?,?,?)",
        rows,
    )
    conn.commit()

    # ── Update machine baseline progress & ML scoring ────────────────────────
    updated_state = record_ingest(packet.machine_id, ts=packet.ts, channels=packet.channels)

    elapsed_ms = (time.monotonic() - t0) * 1000
    metrics.count_ingest("accepted", elapsed_ms / 1000)
    if elapsed_ms > 20:
        _warn_slow_ingest(packet.machine_id, elapsed_ms)

    if flatlined:
        log.warning("Sensor fault (flat-line) on %s: %s", packet.machine_id, flatlined)
    if is_soft_ooo:
        log.info("Soft OOO packet accepted for %s ts=%.3f", packet.machine_id, packet.ts)

    return IngestResponse(
        accepted=True,
        machine_id=packet.machine_id,
        ts=packet.ts,
        baseline_state=updated_state["baseline_state"],
        baseline_pct=updated_state["baseline_pct"],
        sensor_fault=bool(flatlined),
        sensor_fault_channels=flatlined,
        out_of_order=is_soft_ooo,
        message="ok",
    )


_part_cache_machines: set[str] = set()


def forget_machine(machine_id: str) -> None:
    """Drop the cached channel->part map so a re-registered machine reloads its config."""
    _part_cache_machines.discard(machine_id)
    for key in [k for k in _part_cache if k[0] == machine_id]:
        del _part_cache[key]

# Slow-ingest warnings are rate-limited per machine: under load they used to fire on
# almost every packet (20k+ lines in 10 minutes) and the logging itself added latency.
SLOW_INGEST_LOG_INTERVAL_S = 30.0
_slow_ingest: dict[str, tuple[float, int, float]] = {}  # machine -> (last_log_monotonic, suppressed, worst_ms)


def _warn_slow_ingest(machine_id: str, elapsed_ms: float) -> None:
    now = time.monotonic()
    last, suppressed, worst = _slow_ingest.get(machine_id, (0.0, 0, 0.0))
    worst = max(worst, elapsed_ms)
    if now - last < SLOW_INGEST_LOG_INTERVAL_S:
        _slow_ingest[machine_id] = (last, suppressed + 1, worst)
        return
    if suppressed:
        log.warning(
            "Slow ingest for %s: %.1f ms (%d more slow packets in the last %.0fs, worst %.1f ms)",
            machine_id, elapsed_ms, suppressed, SLOW_INGEST_LOG_INTERVAL_S, worst,
        )
    else:
        log.warning("Slow ingest: %.1f ms for %s", elapsed_ms, machine_id)
    _slow_ingest[machine_id] = (now, 0, 0.0)


@router.get(
    "/api/ingest/status",
    summary="Summary of all registered machines and their baseline state",
    dependencies=[Depends(auth_guard)],
)
def ingest_status():
    from app.connectors.mqtt_source import get_mqtt
    from app.services.health_service import list_machines

    mqtt = get_mqtt()
    return {"machines": list_machines(), "mqtt": mqtt.status() if mqtt else {"enabled": False}}
