"""Measure configured local explanation provider latency (TTFT, median, p95, worst) on saved cases."""
from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.explain.providers import configured_provider
from data_tools.eval_explain import _host_and_server_info, _pct


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--provider", default="llama.cpp", choices=("ollama", "llama.cpp"))
    p.add_argument("--model", default="qwen2.5-1.5b-instruct-q4_k_m.gguf")
    p.add_argument("--cases", type=Path, default=Path("artifacts/explain/eval_cases.jsonl"))
    p.add_argument("--endpoint", default="http://127.0.0.1:8080")
    p.add_argument("--timeout", type=float, default=15.0)
    a = p.parse_args()
    os.environ["FORGE_EXPLAIN_PROVIDER"] = a.provider
    os.environ["FORGE_EXPLAIN_MODEL"] = a.model
    os.environ["FORGE_EXPLAIN_TIMEOUT"] = str(a.timeout)
    os.environ["FORGE_EXPLAIN_ENDPOINT"] = a.endpoint
    rows = [json.loads(s) for s in a.cases.read_text().splitlines() if s.strip()]
    provider = configured_provider()
    if not provider:
        raise SystemExit("FAIL: provider configuration unavailable")
    times: list[float] = []
    ttfts: list[float] = []
    ok = 0
    for row in rows:
        if hasattr(provider, "generate_stream_timed"):
            output, ttft, elapsed = provider.generate_stream_timed(row["evidence"])
            if ttft is not None:
                ttfts.append(ttft)
        else:
            start = time.perf_counter()
            output = provider.generate(row["evidence"])
            elapsed = time.perf_counter() - start
        times.append(elapsed)
        ok += output is not None
    print(json.dumps({
        "cases": len(rows),
        "responses": ok,
        "provider": a.provider,
        "model": a.model,
        "system": _host_and_server_info(a.endpoint),
        "ttft_median_seconds": _pct(ttfts, 50) if ttfts else None,
        "ttft_p95_seconds": _pct(ttfts, 95) if ttfts else None,
        "median_latency_seconds": statistics.median(times) if times else 0.0,
        "p95_latency_seconds": _pct(times, 95),
        "worst_latency_seconds": max(times) if times else 0.0,
    }, indent=2))


if __name__ == "__main__":
    main()
