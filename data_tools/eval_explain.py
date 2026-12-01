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


def _bucket_rejection(reason: str) -> str:
    if reason == "invalid_json_or_schema" or reason.startswith(("invalid_json", "invalid_type", "json_not_object", "missing_or_empty_key", "unexpected_or_missing_keys")):
        return "invalid_json_or_schema"
    if reason.startswith("wrong_part_named"):
        return "wrong_part"
    if reason.startswith(("unsupported_fault_claim", "cnn_hint_uncertain_type_claim", "contradicts_cnn_hint")):
        return "unsupported_diagnosis"
    if reason.startswith(("unsupported_number", "unsupported_number_word")):
        return "unsupported_numbers"
    if reason.startswith("severity_contradiction"):
        return "namur_contradiction"
    return "other"


def _host_and_server_info(endpoint: str) -> dict:
    import urllib.parse, urllib.request
    cpu = "unknown"
    try:
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
    except Exception:
        pass
    ram_gb = "unknown"
    try:
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                kb = int(line.split()[1])
                ram_gb = f"{kb / (1024 * 1024):.1f} GiB"
                break
    except Exception:
        pass
    server_info = "unknown"
    try:
        p = urllib.parse.urlsplit(endpoint)
        base = f"{p.scheme}://{p.netloc}"
        for path in ("/props", "/health"):
            try:
                req = urllib.request.Request(base + path, method="GET")
                with urllib.request.urlopen(req, timeout=2.0) as resp:
                    hdr = resp.headers.get("Server", "")
                    body = json.loads(resp.read().decode() or "{}")
                    build = body.get("build_info") or body.get("version") or hdr
                    if build:
                        server_info = str(build)
                        break
            except Exception:
                continue
    except Exception:
        pass
    return {"cpu_model": cpu, "ram_total": ram_gb, "llama_cpp_build": server_info}


def _pct(vals: list[float], q: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round((q / 100.0) * (len(s) - 1)))))
    return s[idx]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cases", type=Path, default=Path("artifacts/explain/eval_cases.jsonl"))
    p.add_argument("--base-model", default=os.getenv("FORGE_EXPLAIN_MODEL", "qwen2.5-1.5b-instruct-q4_k_m.gguf"))
    p.add_argument("--finetuned-model", default=None)
    p.add_argument("--provider", default=os.getenv("FORGE_EXPLAIN_PROVIDER", "llama.cpp"))
    p.add_argument("--endpoint", default=os.getenv("FORGE_EXPLAIN_ENDPOINT", "http://127.0.0.1:8080"))
    p.add_argument("--timeout", type=float, default=float(os.getenv("FORGE_EXPLAIN_TIMEOUT", "15.0")))
    p.add_argument("--report", type=Path, default=Path("docs/explain_eval_report.json"))
    p.add_argument("--manual-review", type=Path, default=Path("docs/explain_manual_review.md"))
    p.add_argument("--dry-run", action="store_true")
    a = p.parse_args()
    if a.dry_run:
        if not a.cases.exists():
            cmd = [sys.executable, "-m", "data_tools.make_explain_eval_cases", "--out", str(a.cases)]
            subprocess.run(cmd, check=True)
        rows = [json.loads(line) for line in a.cases.read_text().splitlines() if line.strip()]
        for row in rows:
            evidence = row["evidence"]; templ = template_for(evidence)
            if not validate_explanation(evidence, templ).valid:
                raise SystemExit(f"FAIL: template rejected for {row['case_id']}")
            if evaluate_one(evidence, "not-json", 0.0)["accepted"]:
                raise SystemExit(f"FAIL: mock invalid response accepted for {row['case_id']}")
        print(json.dumps({"mode": "dry-run", "case_count": len(rows), "template_valid": len(rows), "mock_invalid_rejected": len(rows), "network_calls": 0, "weights_loaded": False}, indent=2))
        return
    if not a.cases.exists():
        subprocess.run([sys.executable, "-m", "data_tools.make_explain_eval_cases", "--out", str(a.cases)], check=True)
    rows = [json.loads(line) for line in a.cases.read_text().splitlines() if line.strip()]
    if len(rows) < 50:
        raise SystemExit(f"Need at least 50 evidence cases; got {len(rows)}")
    os.environ["FORGE_EXPLAIN_LLM"] = "1"
    os.environ["FORGE_EXPLAIN_PROVIDER"] = a.provider
    os.environ["FORGE_EXPLAIN_ENDPOINT"] = a.endpoint
    os.environ["FORGE_EXPLAIN_TIMEOUT"] = str(a.timeout)

    models_to_run = [("base_model", a.base_model)]
    if a.finetuned_model:
        models_to_run.append(("fine_tuned", a.finetuned_model))

    report = {
        "case_count": len(rows),
        "synthetic_case_count": sum(bool(r["synthetic"]) for r in rows),
        "system": _host_and_server_info(a.endpoint),
        "methods": {},
    }
    samples = []
    for method, model in models_to_run:
        os.environ["FORGE_EXPLAIN_MODEL"] = model
        provider = configured_provider()
        if not provider:
            raise SystemExit("FAIL: provider configuration unavailable")
        records = []
        ttfts: list[float] = []
        for row in rows:
            if hasattr(provider, "generate_stream_timed"):
                raw, ttft, elapsed = provider.generate_stream_timed(row["evidence"])
                if ttft is not None:
                    ttfts.append(ttft)
            else:
                start = time.perf_counter()
                raw = provider.generate(row["evidence"])
                elapsed = time.perf_counter() - start
            result = evaluate_one(row["evidence"], raw, elapsed)
            records.append(result)
        parsed_json = [x["json_valid"] for x in records]
        accepted = [x["accepted"] for x in records]
        rej_counts = {k: 0 for k in ("unsupported_diagnosis", "unsupported_numbers", "namur_contradiction", "wrong_part", "invalid_json_or_schema", "other")}
        for x in records:
            if not x["accepted"]:
                rej_counts[_bucket_rejection(x["reason"])] += 1
        lats = [x["latency_seconds"] for x in records]
        report["methods"][method] = {
            "model": model,
            "json_validity_rate": sum(parsed_json) / len(rows),
            "validator_acceptance_rate": sum(accepted) / len(rows),
            "fallback_rate": 1 - sum(accepted) / len(rows),
            "rejection_counts": rej_counts,
            "unsupported_claims_slipped_through": sum(x["accepted"] and unsupported_claim_audit(row["evidence"], x["raw"]) for row, x in zip(rows, records)),
            "ttft_median_seconds": _pct(ttfts, 50) if ttfts else None,
            "cpu_latency_seconds_median": _pct(lats, 50),
            "cpu_latency_seconds_p95": _pct(lats, 95),
            "cpu_latency_seconds_worst": max(lats) if lats else 0.0,
            "raw_outputs": records,
        }
        if method == ("fine_tuned" if a.finetuned_model else "base_model"):
            samples = [(rows[i], records[i]) for i in range(min(20, len(rows)))]

    template_records = [template_for(r["evidence"]) for r in rows]
    template_accepted = [validate_explanation(r["evidence"], t).valid for r, t in zip(rows, template_records)]
    report["methods"]["template_only"] = {
        "json_validity_rate": 1.0,
        "validator_acceptance_rate": sum(template_accepted) / len(rows),
        "fallback_rate": 0.0,
        "unsupported_claims_slipped_through": 0,
        "cpu_latency_seconds_median": 0.0,
    }
    a.report.parent.mkdir(parents=True, exist_ok=True)
    a.report.write_text(json.dumps(report, indent=2) + "\n")
    a.manual_review.parent.mkdir(parents=True, exist_ok=True)
    with a.manual_review.open("w") as f:
        f.write("# Explanation output manual review sample\n\nAll generated cases and model outputs below are experimental. Rows tagged simulated are synthetic.\n")
        for row, result in samples:
            audit_flag = "unsupported (audit)" if (result["accepted"] and unsupported_claim_audit(row["evidence"], result["raw"])) else ("supported (validator)" if result["accepted"] else f"rejected ({result['reason']})")
            f.write(f"\n## {row['case_id']} ({row['category']})\n\n- **Evidence:** `{json.dumps(row['evidence'], sort_keys=True)}`\n- **Output:** `{str(result['raw'])}`\n- **Validator:** `{result['accepted']}` ({result['reason']})\n- **Support status:** `{audit_flag}` (manual check: `[ ] supported / [ ] unsupported / [ ] uncertain`)\n")
    summary = {
        "case_count": len(rows),
        "system": report["system"],
        "template_only_acceptance": report["methods"]["template_only"]["validator_acceptance_rate"],
        "base_model": {k: v for k, v in report["methods"]["base_model"].items() if k != "raw_outputs"},
        "report": str(a.report),
        "manual_review": str(a.manual_review),
    }
    print(json.dumps(summary, indent=2))


if __name__ == "__main__": main()
