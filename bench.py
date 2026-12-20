"""Run naive vs tuned, save results.json for the DEV post table."""
import json, sys
from audit_agent.agent import run_agent, LOCAL_TRACE
mock = "--mock" in sys.argv
results = []
for mode in ("naive", "tuned"):
    LOCAL_TRACE.clear()
    r = run_agent("Audit this ledger: any duplicate, split, or weekend round-amount payments?", mode, mock)
    r["spans"] = [{k: v for k, v in s.items() if k != "t0"} for s in LOCAL_TRACE]
    results.append(r); print(mode, {k: r[k] for k in ("latency_s","input_tokens","output_tokens","tool_calls","tool_errors")})
json.dump(results, open("results.json", "w"), indent=2)
