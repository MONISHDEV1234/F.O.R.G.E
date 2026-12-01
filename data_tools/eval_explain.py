"""Compare template, base local LLM, and fine-tuned local LLM on >=50 saved cases.

The model endpoints must already be running locally. This script never downloads weights.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.explain.chain import build_template_explanation, generate_explanation
from app.explain.providers import configured_provider
from app.explain.validator import validate_explanation


def template_for(evidence):
    part = evidence["part"]; namur = evidence["namur"]; risk = evidence["risk_index"]
    groups = evidence["top_feature_groups"]
    if namur["state"] == "N":
        return {"summary": f"Operating within learned baseline (risk index {risk}).", "likely_cause": "No significant deviation is shown.",
                "recommended_action": f"Continue routine monitoring of {part['label']}.", "confidence_note": "No confirmed fault type."}
    if groups:
        top = groups[0]
        z = top["z_score"]
        return {"summary": f"{part['label']}: {top['feature']} deviates {top['direction']} from baseline (z={z}).",
                "likely_cause": f"The {top['group']} group is the top deviation in the supplied evidence.",
                "recommended_action": f"Inspect {part['label']} and verify operating conditions.",
                "confidence_note": f"NAMUR {namur['state']}; attribution does not confirm a fault type."}
    return {"summary": f"{part['label']} is in NAMUR {namur['state']} (risk index {risk}).", "likely_cause": "No feature group is available.",
            "recommended_action": f"Inspect {part['label']} channels.", "confidence_note": "No confirmed fault type."}


def evaluate_one(evidence, raw, elapsed):
    valid_json = False
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
        valid_json = isinstance(parsed, dict) and set(parsed) == {"summary", "likely_cause", "recommended_action", "confidence_note"}
    except Exception:
        parsed = None
    validation = validate_explanation(evidence, raw) if valid_json else None
    accepted = bool(validation and validation.valid)
    return {"raw": raw, "json_valid": valid_json, "accepted": accepted,
            "reason": validation.reason if validation else "invalid_json_or_schema", "latency_seconds": elapsed}


def unsupported_claim_audit(evidence, raw):
    """Independent second-pass scan over accepted strings for obvious unsupported claims."""
    try:
        obj = json.loads(raw) if isinstance(raw, str) else raw
        text = " ".join(str(v) for v in obj.values()).lower()
    except Exception:
        return False
    if re.search(r"\bconfirmed\s+(?:inner|outer|ball|bearing)[-\w ]{0,24}(?:fault|failure|defect)\b", text):
        return True
    allowed = {float(x) for x in re.findall(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", json.dumps(evidence))}
    return any(float(x) not in allowed for x in re.findall(r"(?<![A-Za-z])[-+]?\d+(?:\.\d+)?", text))


def main():
    p = argparse.ArgumentParser(); p.add_argument("--cases", type=Path, default=Path("artifacts/explain/eval_cases.jsonl")); p.add_argument("--base-model"); p.add_argument("--finetuned-model"); p.add_argument("--report", type=Path, default=Path("docs/explain_eval_report.json")); p.add_argument("--manual-review", type=Path, default=Path("docs/explain_manual_review.md")); p.add_argument("--dry-run", action="store_true"); a = p.parse_args()
    if a.dry_run:
        if not a.cases.exists():
            cmd=[sys.executable,'-m','data_tools.make_explain_eval_cases','--out',str(a.cases)]
            subprocess.run(cmd,check=True)
        rows=[json.loads(line) for line in a.cases.read_text().splitlines() if line.strip()]
        # Use only the deterministic template and a mock invalid provider; no sockets or weights.
        for row in rows:
            evidence=row['evidence']; templ=template_for(evidence)
            if not validate_explanation(evidence,templ).valid:
                raise SystemExit(f"FAIL: template rejected for {row['case_id']}")
            mocked='not-json'
            if evaluate_one(evidence,mocked,0.0)['accepted']:
                raise SystemExit(f"FAIL: mock invalid response accepted for {row['case_id']}")
        print(json.dumps({'mode':'dry-run','case_count':len(rows),'template_valid':len(rows),'mock_invalid_rejected':len(rows),'network_calls':0,'weights_loaded':False},indent=2)); return
    if not a.base_model or not a.finetuned_model: p.error('--base-model and --finetuned-model are required unless --dry-run is used')
    rows = [json.loads(line) for line in a.cases.read_text().splitlines() if line.strip()]
    if len(rows) < 50: raise SystemExit(f"Need at least 50 evidence cases; got {len(rows)}")
    os.environ["FORGE_EXPLAIN_LLM"] = "1"; os.environ["FORGE_EXPLAIN_PROVIDER"] = os.getenv("FORGE_EXPLAIN_PROVIDER", "ollama")
    report = {"case_count": len(rows), "synthetic_case_count": sum(bool(r["synthetic"]) for r in rows), "methods": {}}
    samples = []
    for method, model in (("base_model", a.base_model), ("fine_tuned", a.finetuned_model)):
        os.environ["FORGE_EXPLAIN_MODEL"] = model
        provider = configured_provider()
        records = []
        for row in rows:
            start = time.perf_counter()
            raw = provider.generate(row["evidence"]) if provider else None
            elapsed = time.perf_counter() - start
            result = evaluate_one(row["evidence"], raw, elapsed)
            records.append(result)
        parsed_json = [x["json_valid"] for x in records]
        accepted = [x["accepted"] for x in records]
        report["methods"][method] = {"json_validity_rate": sum(parsed_json) / len(rows),
            "validator_acceptance_rate": sum(accepted) / len(rows), "fallback_rate": 1 - sum(accepted) / len(rows),
            "unsupported_claims_slipped_through": sum(x["accepted"] and unsupported_claim_audit(row["evidence"], x["raw"]) for row, x in zip(rows, records)),
            "cpu_latency_seconds_median": sorted(x["latency_seconds"] for x in records)[len(rows)//2],
            "raw_outputs": records}
        if method == "fine_tuned":
            for i in range(min(20, len(rows))): samples.append((rows[i], records[i]))
    template_records = [template_for(r["evidence"]) for r in rows]
    template_accepted = [validate_explanation(r["evidence"], t).valid for r, t in zip(rows, template_records)]
    report["methods"]["template_only"] = {"json_validity_rate": 1.0, "validator_acceptance_rate": sum(template_accepted)/len(rows),
        "fallback_rate": 0.0, "unsupported_claims_slipped_through": 0, "cpu_latency_seconds_median": 0.0}
    a.report.parent.mkdir(parents=True, exist_ok=True); a.report.write_text(json.dumps(report, indent=2) + "\n")
    a.manual_review.parent.mkdir(parents=True, exist_ok=True)
    with a.manual_review.open("w") as f:
        f.write("# Explanation output manual review sample\n\nAll generated cases and model outputs below are experimental. Rows tagged simulated are synthetic.\n")
        for row, result in samples:
            f.write(f"\n## {row['case_id']} ({row['category']})\n\nEvidence: `{json.dumps(row['evidence'], sort_keys=True)}`\n\nOutput: `{str(result['raw'])}`\n\nValidator: `{result['accepted']}` ({result['reason']})\n")
    print(json.dumps({"report": str(a.report), "manual_review": str(a.manual_review),
                      "base_model_acceptance": report["methods"]["base_model"]["validator_acceptance_rate"],
                      "fine_tuned_acceptance": report["methods"]["fine_tuned"]["validator_acceptance_rate"]}, indent=2))


if __name__ == "__main__": main()
