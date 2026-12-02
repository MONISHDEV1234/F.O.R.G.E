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
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Duplicate timestamp {packet.ts} for machine {packet.machine_id}",
        )
    if is_hard_ooo:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=f"Timestamp {packet.ts} is too far out of order for machine {packet.machine_id}",
        )

    # ── Auto-register machine + load part map ─────────────────────────────────
    machine_state = get_machine_state(packet.machine_id)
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
    if elapsed_ms > 20:
        log.warning("Slow ingest: %.1f ms for %s", elapsed_ms, packet.machine_id)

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


@router.get(
    "/api/ingest/status",
    summary="Summary of all registered machines and their baseline state",
)
def ingest_status():
    from app.services.health_service import list_machines
    return {"machines": list_machines()}
