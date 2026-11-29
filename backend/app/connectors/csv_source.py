"""
app/connectors/csv_source.py — CSV replay connector.

Reads a CSV file with columns: machine_id, device_id, ts, <channel>…
and replays it at the original timestamps (or as fast as possible).

Usage (via admin API or CLI):
    from app.connectors.csv_source import CsvConnector
    c = CsvConnector("/path/to/data.csv", realtime=True)
    c.start()
"""
from __future__ import annotations
import csv
import logging
import threading
import time
from pathlib import Path
from app.connectors.base import BaseConnector
from app.core.config import settings

log = logging.getLogger("forge.csv_source")

REQUIRED_COLS = {"machine_id", "device_id", "ts"}


class CsvConnector(BaseConnector):
    """
    Reads a tidy CSV and feeds the same ingest() function used by all connectors.

    CSV format:
        machine_id,device_id,ts,channel_1,channel_2,...
        cnc_mill_01,csv_replay,1764000000.0,0.31,11.5,...

    realtime=True  → sleeps between rows to replay at original Δt
    realtime=False → replays as fast as possible (useful for testing / preprocessing)
    """

    def __init__(self, path: str | Path, device_key: str = "", realtime: bool = True):
        self._path = Path(path)
        keys = settings.parsed_device_keys()
        self._device_key = device_key or (next(iter(keys)) if keys else "devkey-sim-001")
        self._realtime = realtime
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def name(self) -> str:
        return f"csv:{self._path.name}"

    def start(self) -> None:
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name=f"csv-{self._path.stem}")
        self._thread.start()
        log.info("CsvConnector started: %s (realtime=%s)", self._path, self._realtime)

    def stop(self) -> None:
        self._stop_event.set()

    def _run(self) -> None:
        from app.ingest.router import ingest as _ingest_fn
        from app.ingest.schemas import IngestPacket
        from app.ingest.device_keys import _hash_key, _valid_hashes

        _valid_hashes.add(_hash_key(self._device_key))

        try:
            with self._path.open(newline="") as f:
                reader = csv.DictReader(f)
                if not REQUIRED_COLS.issubset(set(reader.fieldnames or [])):
                    log.error("CSV missing required columns: %s", REQUIRED_COLS)
                    return

                channel_cols = [c for c in (reader.fieldnames or []) if c not in REQUIRED_COLS]
                prev_ts: float | None = None

                for row in reader:
                    if self._stop_event.is_set():
                        break
                    try:
                        ts = float(row["ts"])
                        channels = {}
                        for ch in channel_cols:
                            if row[ch].strip():
                                channels[ch] = float(row[ch])

                        if not channels:
                            continue

                        if self._realtime and prev_ts is not None:
                            delta = ts - prev_ts
                            if 0 < delta < 10.0:   # don't sleep > 10s for large gaps
                                time.sleep(delta)
                        prev_ts = ts

                        packet = IngestPacket(
                            machine_id=row["machine_id"],
                            device_id=row.get("device_id", "csv_replay"),
                            ts=ts,
                            channels=channels,
                        )
                        _ingest_fn(packet, _key=self._device_key)

                    except Exception as e:
                        log.debug("CSV row error: %s — %s", row, e)

            log.info("CsvConnector finished: %s", self._path)
        except FileNotFoundError:
            log.error("CSV file not found: %s", self._path)
