# AuditAgent — Sentry Agent Tracing Challenge

An internal-audit agent that hunts duplicate payments, split payments under an
approval threshold, and weekend round-amount postings in a synthetic ledger,
traced end-to-end with Sentry Agent Tracing.

Built for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)
on DEV. The ledger in `data/ledger.csv` is synthetic (187 rows, planted
anomalies) — no real company data.

## What it finds

- **Duplicate payment** — same vendor + amount + invoice paid twice
  (INV-7781, Rp4,750,000)
- **Split payments** — several payments to one vendor on one day, each just
  under the Rp10,000,000 approval threshold (Rp17.7M and Rp29.5M days)
- **Weekend round amounts** — round-sum postings on Saturdays/Sundays

## Quick demo (no keys needed)

```bash
python3 bench.py --mock
```

Runs both modes against a scripted mock model and prints token/tool stats.
Mock numbers are for plumbing only — not submission traces.

## Real run (traces to Sentry)

1. Create a free [Sentry](https://sentry.io) account and a Python project;
   copy its DSN.
2. Get an LLM API key (e.g. [Gemini AI Studio](https://aistudio.google.com/apikey),
   free tier works).
3. Install and run:

```bash
pip install -r requirements.txt
export SENTRY_DSN="https://<public-key>@<org>.ingest.sentry.io/<project-id>"
export LLM_API_KEY="<your-key>"
export LLM_MODEL="gemini-flash-latest"
python3 bench.py          # naive vs tuned, writes results.json
```

Any OpenAI-compatible endpoint works: set `LLM_BASE_URL`
(Gemini default, Groq, Ollama `http://localhost:11434/v1`, ...).
See `.env.example`. Never commit real keys or DSNs.

4. Open Sentry → Explore / Agents for your project: two runs,
   releases `audit-agent@naive` and `audit-agent@tuned`.

## Results (real run, Gemini 3.5 Flash-Lite)

| Mode | Input tokens | Output tokens | Tool calls | Latency |
|---|---|---|---|---|
| naive | 13,910 | 1,057 | 4 | 4.09s |
| tuned | 1,885 | 445 | 4 | 3.00s |

Same findings, 7.4x fewer input tokens. In `naive` mode
`summarize_ledger` dumped all 187 rows (23,771 chars) into context and every
later model call re-paid for them; `tuned` returns aggregates only (239 chars).
Full numbers in `results.json`.

## What gets traced

- `gen_ai.invoke_agent` root span per run, with totals (tokens, tool calls, errors)
- `gen_ai.chat` per model call, with `gen_ai.usage.input/output_tokens`
- `gen_ai.execute_tool` per tool call, with arguments, result, and error status
  on broken tool calls

Manual instrumentation with `sentry-sdk` 3.x following the `gen_ai.*` span
conventions — no agent framework, plain Python tool-calling loop.

## Layout

```
audit_agent/agent.py   agent loop + Sentry spans
audit_agent/tools.py   ledger tools (duplicates, splits, weekend, summary)
bench.py               naive vs tuned benchmark -> results.json
data/ledger.csv        synthetic ledger with planted anomalies
tests/test_agent.py    tests
devto-draft.md         DEV submission draft
```

## Tests

```bash
pip install pytest
python3 -m pytest tests -q
```
