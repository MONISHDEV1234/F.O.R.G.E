"""
Measure false alarms when a healthy machine changes load or speed, and fault detection.

Runs the virtual lab generator straight through MachineBaselineEngine (no HTTP, synthetic time),
so a 10-minute run takes seconds. Each scenario: 60 s healthy warmup at the starting operating
point, then the scenario. Reports, per scenario over N seeds:

  healthy M+   share of scored part-readings in M/O/F while the machine is healthy
  healthy O+   same for O/F (what raises alerts)
  fault TPR    share of readings on the faulted part in M/O/F while the fault is active
  unlearned    share of part-readings reported as "operating point not learned yet"

Usage (from backend/):  venv/bin/python ../evaluation/operating_regimes.py [--seeds 5] [--json out.json]
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

os.environ.setdefault("DB_PATH", os.path.join(tempfile.mkdtemp(), "eval.db"))
os.environ.setdefault("FORGE_PERSIST_MODELS", "0")
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))

from app.core.config import settings  # noqa: E402
from app.core.db import init_db  # noqa: E402
from app.ml.baseline import MachineBaselineEngine  # noqa: E402
from app.virtual_lab.models import FaultConfig, OperatingTransition, VirtualMachineConfig  # noqa: E402
from app.virtual_lab.signals import VirtualMachineGenerator  # noqa: E402

HZ = 10.0
WARMUP_S = 60.0
FAULT_PART = "spindle"


def scenarios() -> dict[str, dict]:
    w = WARMUP_S
    return {
        "steady": {"duration": w + 240, "transitions": []},
        "load_step": {"duration": w + 240, "transitions": [OperatingTransition(start_s=w + 30, end_s=w + 32, target_load=0.85)]},
        "load_ramp_and_back": {
            "duration": w + 240,
            "transitions": [OperatingTransition(start_s=w + 30, end_s=w + 90, target_load=0.95, restore_after_s=w + 150, restore_duration_s=60)],
        },
        "rpm_change": {"duration": w + 240, "transitions": [OperatingTransition(start_s=w + 30, end_s=w + 40, target_rpm=4500)]},
        "fault_at_learned_point": {"duration": w + 180, "transitions": [], "fault_at": w + 60},
        "fault_after_load_step": {
            "duration": w + 300,
            "transitions": [OperatingTransition(start_s=w + 30, end_s=w + 32, target_load=0.85)],
            "fault_at": w + 200,
        },
    }


def run(name: str, spec: dict, seed: int, learn_after_s: float | None) -> dict:
    eng = MachineBaselineEngine()
    mid = f"eval_{name}_{seed}"
    faults = []
    if "fault_at" in spec:
        faults = [FaultConfig(fault_type="inner_race", onset_s=spec["fault_at"], severity=0.8, ramp_s=5.0, seed=seed + 100)]
    cfg = VirtualMachineConfig(machine_id=mid, rpm=3200.0, load=0.4, sample_hz=HZ, seed=seed, transitions=spec["transitions"], faults=faults)
    gen = VirtualMachineGenerator(cfg, start_ts=1_800_000_000.0)
    warm_n = int(WARMUP_S * HZ)
    state = "collecting"
    c = {"healthy_n": 0, "healthy_m": 0, "healthy_o": 0, "fault_n": 0, "fault_hit": 0, "unlearned": 0, "scored_n": 0}
    learned_requested = False
    for i in range(int(spec["duration"] * HZ)):
        pkt = gen.next_packet()
        if pkt is None:
            continue
        eng.process_packet(mid, pkt.ts, pkt.channels, state)
        if state == "collecting" and i + 1 >= warm_n:
            state = "trained"
        if state == "trained" and eng.fit_machine_baselines(mid):
            state = "active"
        # Optional: an engineer confirms the new operating point N s after the change (before any fault).
        if learn_after_s is not None and not learned_requested and i % 10 == 0:
            change_at = WARMUP_S + 30
            if change_at + learn_after_s <= pkt.elapsed_s < spec.get("fault_at", float("inf")):
                out = eng.learn_operating_point(mid)
                learned_requested = bool(out["learned"]) and not out["waiting"]
        if state != "active" or i % 5:
            continue
        faulty = pkt.ground_truth_fault != "healthy" and pkt.ground_truth_severity > 0.2
        for pid, rt in eng._machines[mid].items():
            code = rt.namur.code
            if getattr(rt, "operating_state", None) == "unlearned":
                c["unlearned"] += 1
            c["scored_n"] += 1
            if faulty and pid == FAULT_PART:
                c["fault_n"] += 1
                c["fault_hit"] += code in ("M", "O", "F")
            elif not faulty:
                c["healthy_n"] += 1
                c["healthy_m"] += code in ("M", "O", "F")
                c["healthy_o"] += code in ("O", "F")
    return c


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--learn-after", type=float, default=None, help="call learn_operating_point N s after the change")
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    settings.baseline_warmup_samples = int(WARMUP_S * HZ)
    init_db()
    results = {}
    print(f"{'scenario':24s} {'healthy M+':>10s} {'healthy O+':>10s} {'fault TPR':>9s} {'unlearned':>9s}")
    for name, spec in scenarios().items():
        tot: dict[str, int] = {}
        for seed in range(args.seeds):
            for k, v in run(name, spec, seed, args.learn_after).items():
                tot[k] = tot.get(k, 0) + v
        pct = lambda a, b: (100.0 * a / b) if b else None  # noqa: E731
        r = {
            "healthy_m_plus_pct": pct(tot["healthy_m"], tot["healthy_n"]),
            "healthy_o_plus_pct": pct(tot["healthy_o"], tot["healthy_n"]),
            "fault_tpr_pct": pct(tot["fault_hit"], tot["fault_n"]),
            "unlearned_pct": pct(tot["unlearned"], tot["scored_n"]),
        }
        results[name] = r
        fmt = lambda v: "   -" if v is None else f"{v:6.1f}%"  # noqa: E731
        print(f"{name:24s} {fmt(r['healthy_m_plus_pct']):>10s} {fmt(r['healthy_o_plus_pct']):>10s} {fmt(r['fault_tpr_pct']):>9s} {fmt(r['unlearned_pct']):>9s}")
    if args.json:
        with open(args.json, "w") as fh:
            json.dump({"seeds": args.seeds, "learn_after_s": args.learn_after, "results": results}, fh, indent=2)


if __name__ == "__main__":
    main()
