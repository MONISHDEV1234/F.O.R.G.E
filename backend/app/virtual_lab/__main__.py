"""CLI entrypoint for the FORGE Virtual Sensor Laboratory."""

from __future__ import annotations

import argparse
import json
import sys

from app.virtual_lab.models import FAULT_TYPES
from app.virtual_lab.runner import VirtualLabRunner
from app.virtual_lab.scenarios import SCENARIOS, build_scenario


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    p = argparse.ArgumentParser(
        prog="python -m app.virtual_lab",
        description="FORGE Virtual Sensor Laboratory — deterministic telemetry generator for /api/ingest.",
    )
    p.add_argument("--list-scenarios", action="store_true", help="List available scenarios and exit")
    p.add_argument("--list-faults", action="store_true", help="List supported fault types and exit")
    p.add_argument("--scenario", default="healthy_baseline", choices=SCENARIOS, help="Scenario name")
    p.add_argument("--fault", default="inner_race", choices=FAULT_TYPES, help="Fault type for fault scenarios")
    p.add_argument("--machines", type=int, default=1, help="Number of virtual machines")
    p.add_argument("--machine-ids", nargs="+", default=None, help="Explicit machine IDs")
    p.add_argument("--rpm", type=float, default=3200.0, help="Baseline RPM")
    p.add_argument("--load", type=float, default=0.4, help="Baseline normalized load (0.0-1.5)")
    p.add_argument("--hz", type=float, default=10.0, help="Sampling rate in Hz")
    p.add_argument("--duration", type=float, default=10.0, help="Scenario duration in seconds")
    p.add_argument("--seed", type=int, default=42, help="Deterministic random seed")
    p.add_argument("--endpoint", default="http://127.0.0.1:8000", help="Backend base URL")
    p.add_argument("--device-key", default="devkey-sim-001", help="X-Device-Key header")
    p.add_argument("--realtime", action="store_true", help="Pace packet emission at --hz")
    p.add_argument("--out", default=None, help="Optional JSON path to write RunSummary")
    return p.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    if args.list_scenarios:
        print("Available scenarios:", ", ".join(SCENARIOS))
        return 0
    if args.list_faults:
        print("Available fault types:", ", ".join(FAULT_TYPES))
        return 0

    configs = build_scenario(
        args.scenario,
        seed=args.seed,
        rpm=args.rpm,
        load=args.load,
        sample_hz=args.hz,
        duration_s=args.duration,
        machines=args.machines,
        fault_type=args.fault,
        machine_ids=args.machine_ids,
    )
    runner = VirtualLabRunner(
        configs,
        scenario_name=args.scenario,
        seed=args.seed,
        endpoint=args.endpoint,
        device_key=args.device_key,
    )
    summary = runner.run(duration_s=args.duration, realtime=args.realtime)
    payload = json.dumps(summary.to_dict(), indent=2)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload)
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())
