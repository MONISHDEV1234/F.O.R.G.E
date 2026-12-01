"""Create explicitly synthetic evidence->explanation pairs for optional LoRA training."""
from __future__ import annotations

import argparse
import json
import random
from pathlib import Path


def main():
    p = argparse.ArgumentParser(); p.add_argument("--machine", type=Path, default=Path("backend/config/machines/cnc_mill.json")); p.add_argument("--out", type=Path, default=Path("artifacts/explain/synthetic_explanations.jsonl")); p.add_argument("--seed", type=int, default=42); a = p.parse_args()
    machine = json.loads(a.machine.read_text()); rng = random.Random(a.seed)
    summaries = ["{part} shows a deviation in {group}; this evidence does not establish a fault type.",
                 "The {group} features differ from baseline on {part}; treat this as an alert for inspection.",
                 "Observed evidence for {part} points to {group} deviation only, without a confirmed fault."]
    actions = ["Inspect {part} and verify the relevant sensor and operating conditions.",
               "Review {part} channels and check the condition during a controlled inspection.",
               "Continue monitoring {part}; arrange an inspection if this alert persists."]
    rows = []
    for spec in machine["parts"]:
        part = {"id": spec["id"], "label": spec["label"]}
        modes = spec.get("fault_modes", []) or ["unclassified condition"]
        sensors = spec.get("sensors", [])
        for i, mode in enumerate(modes):
            # The table mode selects a synthetic scenario and wording variant only;
            # it is deliberately omitted from evidence and output as a diagnosis.
            sensor = sensors[i % len(sensors)] if sensors else "sensor"
            group = "envelope" if sensor.startswith("env_") else "fft_band" if sensor.startswith("fft_band_") else "time_domain"
            for state, risk, hint_label in (("N", 18.0, "uncertain"), ("M", 46.0, "uncertain"),
                                             ("O", 67.0, "uncertain"), ("F", 88.0, "uncertain")):
                z = round(2.0 + (i % 7) * 0.47, 2)
                ev = {"part": part, "namur": {"state": state}, "risk_index": f"{risk:.1f}/100",
                      "top_feature_groups": [] if state == "N" else [{"group": group, "z_score": z}],
                      "trend": {"status": "synthetic", "direction": rng.choice(["stable", "increasing"])},
                      "data_source": "synthetic", "simulated": True,
                      "fault_type_hint": {"label": hint_label, "probability": 0.4}}
                if state == "N":
                    out = {"summary": "Operation is within the supplied baseline evidence.",
                           "likely_cause": "No significant deviation is shown in this synthetic case.",
                           "recommended_action": f"Continue routine monitoring of {part['label']}.",
                           "confidence_note": "Synthetic example; no fault type is confirmed."}
                else:
                    out = {"summary": rng.choice(summaries).format(part=part["label"], group=group),
                           "likely_cause": f"The supplied evidence identifies {group} deviation only; no fault type is confirmed.",
                           "recommended_action": rng.choice(actions).format(part=part["label"], mode=mode),
                           "confidence_note": "Synthetic example. The uncertain CNN hint and feature attribution do not diagnose a fault."}
                rows.append({"synthetic": True, "fault_mode_table_scenario": mode, "evidence": ev, "output": out})
    rng.shuffle(rows)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    with a.out.open("w") as f:
        for row in rows: f.write(json.dumps(row, sort_keys=True) + "\n")
    print(json.dumps({"synthetic": True, "examples": len(rows), "seed": a.seed, "output": str(a.out)}))


if __name__ == "__main__": main()
