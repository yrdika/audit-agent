"""Audit anomaly agent with Sentry Agent Tracing (manual gen_ai spans).

Works with any OpenAI-compatible endpoint (Gemini AI Studio, Groq, Ollama...).
Env: LLM_API_KEY, LLM_BASE_URL (default Gemini), LLM_MODEL, SENTRY_DSN.
--mock runs a scripted fake model for plumbing tests ONLY (not for submission).
"""
import argparse, json, os, time, urllib.request
from contextlib import contextmanager

from .tools import run_tool, tool_schemas

try:
    import sentry_sdk
except ImportError:  # tracing becomes local-only; agent still runs
    sentry_sdk = None

LOCAL_TRACE = []  # mirror of spans, for demo/debugging without a DSN

@contextmanager
def span(name, op, **attrs):
    rec = {"name": name, "op": op, "attrs": dict(attrs), "status": "ok", "t0": time.time()}
    LOCAL_TRACE.append(rec)
    if sentry_sdk and os.environ.get("SENTRY_DSN"):
        with sentry_sdk.start_span(name=name, attributes={
                **attrs, "gen_ai.operation.name": op.removeprefix("gen_ai."),
                "sentry.op": op}) as s:
            try:
                yield rec, s
            except Exception as e:
                rec["status"] = "error"; rec["error"] = type(e).__name__
                s.status = "error"; s.set_attribute("error.type", type(e).__name__)
                raise
            finally:
                rec["duration_s"] = round(time.time() - rec["t0"], 3)
                for k, v in rec["attrs"].items():
                    s.set_attribute(k, v)
    else:
        try:
            yield rec, None
        except Exception as e:
            rec["status"] = "error"; rec["error"] = type(e).__name__
            raise
        finally:
            rec["duration_s"] = round(time.time() - rec["t0"], 3)

SYSTEM_NAIVE = ("You are an internal audit assistant. " * 40 +
    "Investigate the ledger thoroughly. Call summarize_ledger first, then check "
    "duplicates, split payments and weekend round amounts. Explain every finding.")
SYSTEM_TUNED = ("You are an internal audit assistant. Use tools to check duplicates, "
    "split payments (threshold Rp10,000,000) and weekend round amounts. "
    "Report only concrete findings with txn ids. Be concise.")

def call_llm(messages, model):
    base = os.environ.get("LLM_BASE_URL", "https://generativelanguage.googleapis.com/v1beta/openai")
    body = json.dumps({"model": model, "messages": messages, "tools": tool_schemas()}).encode()
    req = urllib.request.Request(base.rstrip("/") + "/chat/completions", data=body, headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {os.environ['LLM_API_KEY']}"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)

class MockLLM:
    """Scripted model: calls each tool once, then answers. Plumbing test only."""
    def __init__(self): self.step = 0
    def __call__(self, messages, model):
        self.step += 1
        names = ["summarize_ledger", "find_duplicates", "find_split_payments", "find_weekend_round_amounts"]
        est = lambda s: max(1, len(json.dumps(s)) // 4)
        if self.step <= len(names):
            name = names[self.step - 1]
            msg = {"role": "assistant", "content": None, "tool_calls": [
                {"id": f"call_{self.step}", "type": "function",
                 "function": {"name": name, "arguments": "{}"}}]}
        else:
            msg = {"role": "assistant", "content": "Mock audit complete. See tool results above."}
        return {"choices": [{"message": msg}],
                "usage": {"prompt_tokens": est(messages), "completion_tokens": est(msg)}}

def run_agent(question: str, mode: str = "tuned", mock: bool = False) -> dict:
    model = os.environ.get("LLM_MODEL", "gemini-flash-latest")
    if sentry_sdk and os.environ.get("SENTRY_DSN"):
        sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], traces_sample_rate=1.0,
                        release=f"audit-agent@{mode}",
                        data_collection={"gen_ai": {"inputs": True, "outputs": True}})
    naive = mode == "naive"
    messages = [{"role": "system", "content": SYSTEM_NAIVE if naive else SYSTEM_TUNED},
                {"role": "user", "content": question}]
    llm = MockLLM() if mock else call_llm
    totals = {"input_tokens": 0, "output_tokens": 0, "tool_calls": 0, "tool_errors": 0, "steps": 0}
    t0 = time.time()
    with span("invoke_agent AuditAgent", "gen_ai.invoke_agent",
              **{"gen_ai.agent.name": "AuditAgent", "gen_ai.request.model": model,
                 "agent.mode": mode, "agent.mock": mock}) as (root, _):
        for _ in range(10 if naive else 6):
            totals["steps"] += 1
            with span(f"chat {model}", "gen_ai.chat",
                      **{"gen_ai.request.model": model}) as (rec, _s):
                resp = llm(messages, model)
                usage = resp.get("usage", {})
                rec["attrs"]["gen_ai.usage.input_tokens"] = usage.get("prompt_tokens", 0)
                rec["attrs"]["gen_ai.usage.output_tokens"] = usage.get("completion_tokens", 0)
            totals["input_tokens"] += usage.get("prompt_tokens", 0)
            totals["output_tokens"] += usage.get("completion_tokens", 0)
            msg = resp["choices"][0]["message"]
            messages.append(msg)
            if not msg.get("tool_calls"):
                answer = msg.get("content") or ""
                break
            for tc in msg["tool_calls"]:
                name = tc["function"]["name"]
                args = json.loads(tc["function"].get("arguments") or "{}")
                totals["tool_calls"] += 1
                try:
                    with span(f"execute_tool {name}", "gen_ai.execute_tool",
                              **{"gen_ai.tool.name": name,
                                 "gen_ai.tool.call.arguments": json.dumps(args)}) as (rec, _s):
                        result = run_tool(name, args, naive=naive)
                        rec["attrs"]["gen_ai.tool.call.result"] = result[:2000]
                        rec["attrs"]["tool.result_chars"] = len(result)
                except Exception as e:  # broken tool call: traced, fed back, agent recovers
                    totals["tool_errors"] += 1
                    result = json.dumps({"error": f"{type(e).__name__}: {e}"})
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
        else:
            answer = "(stopped: step limit reached)"
        root["attrs"].update({f"agent.{k}": v for k, v in totals.items()})
        root["attrs"]["gen_ai.usage.input_tokens"] = totals["input_tokens"]
        root["attrs"]["gen_ai.usage.output_tokens"] = totals["output_tokens"]
    if sentry_sdk and os.environ.get("SENTRY_DSN"):
        sentry_sdk.flush(timeout=10)
    return {"answer": answer, "mode": mode, "mock": mock,
            "latency_s": round(time.time() - t0, 2), **totals}

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["naive", "tuned"], default="tuned")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("question", nargs="?",
                    default="Audit this ledger: any duplicate, split, or weekend round-amount payments?")
    a = ap.parse_args()
    print(json.dumps(run_agent(a.question, a.mode, a.mock), indent=2))
