"""
Replay connector — feeds stored feature data into /api/ingest as if it were live sensor data.

Supports:
  - HUST NPZ:    replays one class (e.g. normal or inner) as a single-channel ingest stream
  - CSV:         replays a tidy CSV (columns: ts, machine_id, channel, value)
  - Synthetic:   generates timestamps from scratch (option --synthetic-ts)

Timestamps:
  By default, timestamps are generated synthetically at the given --hz rate.
  With --real-ts the replay spacing mirrors the original segment spacing (Δt = segment/fs).
  With --jitter N a uniform random jitter ±N seconds is added to each ts.

Usage (standalone):
    python -m app.connectors.replay --source hust --class-name inner \
           --machine cnc_mill_benchmark --hz 2 --duration 30

Programmatic (used by tests):
    from app.connectors.replay import HustReplayConnector
    conn = HustReplayConnector(npz_path, class_name="inner", hz=2.0)
    async for packet in conn.stream():
        ...
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import random
import time
from pathlib import Path
from typing import AsyncIterator

import numpy as np

from app.ingest.schemas import IngestPacket

logger = logging.getLogger(__name__)

# ── Helpers ───────────────────────────────────────────────────────────────────

def _add_jitter(ts: float, jitter_s: float) -> float:
    """Add uniform random jitter ±jitter_s to a timestamp."""
    return ts + random.uniform(-jitter_s, jitter_s)


def _feature_row_to_channels(row: np.ndarray, feature_names: list[str]) -> dict[str, float]:
    """
    Map a feature vector back to named channels for the ingest packet.
    We re-use the same feature names so the ML layer reads them directly.
    """
    return {name: float(row[i]) for i, name in enumerate(feature_names)}


# ── HUST NPZ replay ───────────────────────────────────────────────────────────

class HustReplayConnector:
    """
    Replay one HUST fault-class from hust_features.npz as an ingest stream.

    Each feature vector becomes one IngestPacket with channels named after
    the HUST feature names (rms, crest_factor, kurtosis, …).

    Parameters
    ----------
    npz_path:    Path to data/processed/hust_features.npz
    class_name:  One of normal / inner / outer / ball / inner_ball / inner_outer / outer_ball
    machine_id:  machine_id written into IngestPacket
    device_id:   device_id written into IngestPacket
    hz:          Packet-emission rate in packets/second (real-time throttle)
    jitter_s:    ±seconds of random timestamp jitter (0 = none)
    loop:        If True, loop endlessly; if False, yield once through the data
    start_ts:    Base Unix timestamp (default: now)
    """

    SOURCE_LABEL = "HUST Bearing Dataset (real academic dataset, replay mode)"

    def __init__(
        self,
        npz_path: Path | str,
        class_name: str = "normal",
        machine_id: str = "cnc_mill_benchmark",
        device_id: str = "replay_hust",
        hz: float = 2.0,
        jitter_s: float = 0.0,
        loop: bool = False,
        start_ts: float | None = None,
    ):
        self.npz_path   = Path(npz_path)
        self.class_name = class_name
        self.machine_id = machine_id
        self.device_id  = device_id
        self.hz         = max(hz, 0.001)
        self.jitter_s   = jitter_s
        self.loop       = loop
        self.start_ts   = start_ts or time.time()
        self._data: np.ndarray | None     = None
        self._features: list[str] | None  = None

    def _load(self) -> tuple[np.ndarray, list[str]]:
        """Lazy-load NPZ. Returns (X, feature_names)."""
        if self._data is None:
            npz = np.load(str(self.npz_path), allow_pickle=True)
            key = f"X_{self.class_name}"
            if key not in npz.files:
                available = [f[2:] for f in npz.files if f.startswith("X_")]
                raise ValueError(
                    f"Class '{self.class_name}' not in NPZ. Available: {available}"
                )
            meta = npz["metadata"].item()
            self._data     = npz[key]                        # (N, n_features)
            self._features = meta["feature_names"]
            logger.info(
                "HustReplayConnector: loaded %d segments of class '%s' from %s",
                len(self._data), self.class_name, self.npz_path,
            )
        return self._data, self._features

    async def stream(self) -> AsyncIterator[IngestPacket]:
        """Yield IngestPackets at self.hz rate."""
        X, feature_names = self._load()
        interval = 1.0 / self.hz
        ts = self.start_ts
        idx = 0
        total = len(X)

        while True:
            row  = X[idx % total]
            channels = _feature_row_to_channels(row, feature_names)
            pkt_ts   = _add_jitter(ts, self.jitter_s) if self.jitter_s else ts

            yield IngestPacket(
                machine_id=self.machine_id,
                device_id=self.device_id,
                ts=pkt_ts,
                channels=channels,
            )

            ts  += interval
            idx += 1
            if idx >= total and not self.loop:
                break
            await asyncio.sleep(interval)

    async def feed_ingest_endpoint(
        self,
        base_url: str = "http://127.0.0.1:8000",
        device_key: str = "devkey-sim-001",
    ) -> int:
        """
        Drive the /api/ingest HTTP endpoint from this stream.
        Returns number of packets sent.
        Returns immediately on network error (logs warning).
        """
        import httpx

        sent = 0
        async with httpx.AsyncClient(base_url=base_url, timeout=5.0) as client:
            async for pkt in self.stream():
                try:
                    resp = await client.post(
                        "/api/ingest",
                        json=pkt.model_dump(),
                        headers={"X-Device-Key": device_key},
                    )
                    if resp.status_code not in (200, 201):
                        logger.warning("Ingest returned %d: %s", resp.status_code, resp.text[:200])
                    else:
                        sent += 1
                except Exception as exc:
                    logger.warning("Ingest HTTP error: %s", exc)
        return sent


# ── CSV tidy replay ───────────────────────────────────────────────────────────

class CsvTidyReplayConnector:
    """
    Replay a tidy CSV with columns: ts, machine_id, channel, value.

    If the CSV has a 'ts' column those timestamps are used directly
    (preserving original Δt spacing in wall-clock time). Otherwise
    timestamps are generated synthetically at --hz.
    """

    def __init__(
        self,
        csv_path: Path | str,
        hz: float = 1.0,
        jitter_s: float = 0.0,
        loop: bool = False,
    ):
        self.csv_path = Path(csv_path)
        self.hz       = hz
        self.jitter_s = jitter_s
        self.loop     = loop

    def _load_groups(self) -> list[tuple[float, str, dict[str, float]]]:
        """
        Load CSV, group by (ts, machine_id), return list of
        (ts, machine_id, {channel: value}) sorted by ts.
        """
        import csv
        groups: dict[tuple[float, str], dict[str, float]] = {}
        with open(self.csv_path, newline="") as f:
            reader = csv.DictReader(f)
            for row in reader:
                machine_id = row.get("machine_id", "unknown")
                channel    = row.get("channel", "")
                try:
                    value = float(row.get("value", ""))
                    ts    = float(row.get("ts", time.time()))
                except ValueError:
                    continue
                key = (ts, machine_id)
                if key not in groups:
                    groups[key] = {}
                groups[key][channel] = value

        return [(ts, mid, ch) for (ts, mid), ch in sorted(groups.items())]

    async def stream(self) -> AsyncIterator[IngestPacket]:
        groups = self._load_groups()
        if not groups:
            logger.warning("CsvTidyReplayConnector: no valid rows in %s", self.csv_path)
            return

        interval = 1.0 / self.hz
        while True:
            prev_ts = groups[0][0]
            for ts, machine_id, channels in groups:
                # Honour original spacing
                delay = ts - prev_ts
                prev_ts = ts
                await asyncio.sleep(max(delay, 0.0))

                pkt_ts = _add_jitter(ts, self.jitter_s) if self.jitter_s else ts
                yield IngestPacket(
                    machine_id=machine_id,
                    device_id="replay_csv",
                    ts=pkt_ts,
                    channels={k: v for k, v in channels.items() if np.isfinite(v)},
                )

            if not self.loop:
                break
            await asyncio.sleep(interval)


# ── CLI entrypoint ────────────────────────────────────────────────────────────

async def _cli_run(args: argparse.Namespace) -> None:
    if args.source == "hust":
        npz = Path(args.npz) if args.npz else Path("data/processed/hust_features.npz")
        conn = HustReplayConnector(
            npz_path=npz,
            class_name=args.class_name,
            machine_id=args.machine,
            device_id="replay_cli",
            hz=args.hz,
            jitter_s=args.jitter,
            loop=args.loop,
        )
        if args.endpoint:
            sent = await conn.feed_ingest_endpoint(
                base_url=args.base_url,
                device_key=args.key,
            )
            print(f"Sent {sent} packets to {args.base_url}/api/ingest")
        else:
            async for pkt in conn.stream():
                print(f"  ts={pkt.ts:.3f}  machine={pkt.machine_id}  "
                      f"channels={list(pkt.channels.keys())[:3]} …")
    elif args.source == "csv":
        if not args.csv:
            print("ERROR: --csv required for source=csv")
            return
        conn = CsvTidyReplayConnector(
            csv_path=Path(args.csv),
            hz=args.hz,
            jitter_s=args.jitter,
            loop=args.loop,
        )
        if args.endpoint:
            async for pkt in conn.stream():
                print(f"  ts={pkt.ts:.3f}  machine={pkt.machine_id}")
        else:
            async for pkt in conn.stream():
                print(f"  ts={pkt.ts:.3f}  machine={pkt.machine_id}  channels={len(pkt.channels)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source",     choices=["hust", "csv"], default="hust")
    parser.add_argument("--class-name", default="normal",
                        help="HUST class: normal/inner/outer/ball/…")
    parser.add_argument("--npz",        help="Path to hust_features.npz")
    parser.add_argument("--csv",        help="Path to tidy CSV (for source=csv)")
    parser.add_argument("--machine",    default="cnc_mill_benchmark")
    parser.add_argument("--hz",         type=float, default=2.0)
    parser.add_argument("--jitter",     type=float, default=0.0,
                        help="±seconds of random timestamp jitter")
    parser.add_argument("--loop",       action="store_true",
                        help="Loop data endlessly")
    parser.add_argument("--endpoint",   action="store_true",
                        help="POST to /api/ingest instead of printing")
    parser.add_argument("--base-url",   default="http://127.0.0.1:8000")
    parser.add_argument("--key",        default="devkey-sim-001",
                        help="X-Device-Key header value")
    args = parser.parse_args()
    asyncio.run(_cli_run(args))
