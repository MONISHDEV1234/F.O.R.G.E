"""Measure configured local explanation provider latency on saved cases."""
from __future__ import annotations
import argparse, json, os, statistics, sys, time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]; sys.path.insert(0,str(ROOT/'backend'))
from app.explain.providers import configured_provider

def main():
    p=argparse.ArgumentParser(); p.add_argument('--provider',required=True,choices=('ollama','llama.cpp')); p.add_argument('--model',required=True); p.add_argument('--cases',type=Path,required=True); p.add_argument('--endpoint'); p.add_argument('--timeout',type=float,default=30); a=p.parse_args()
    os.environ['FORGE_EXPLAIN_PROVIDER']=a.provider; os.environ['FORGE_EXPLAIN_MODEL']=a.model; os.environ['FORGE_EXPLAIN_TIMEOUT']=str(a.timeout)
    if a.endpoint: os.environ['FORGE_EXPLAIN_ENDPOINT']=a.endpoint
    rows=[json.loads(s) for s in a.cases.read_text().splitlines() if s.strip()]
    provider=configured_provider()
    if not provider: raise SystemExit('FAIL: provider configuration unavailable')
    times=[]; ok=0
    for row in rows:
        start=time.perf_counter(); output=provider.generate(row['evidence']); times.append(time.perf_counter()-start); ok+=output is not None
    print(json.dumps({'cases':len(rows),'responses':ok,'median_latency_seconds':statistics.median(times),'mean_latency_seconds':statistics.mean(times),'provider':a.provider,'model':a.model},indent=2))
if __name__=='__main__': main()
