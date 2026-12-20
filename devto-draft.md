---
title: My audit agent read the whole ledger on every step. Sentry traces showed the token bill.
published: false
tags: devchallenge, sentrychallenge
---

*This is a submission for the [Sentry Agent Tracing Challenge](https://dev.to/challenges/sentry-2026-12-02)*

## What I Built

I'm an internal auditor by day, so I built the agent I actually want at work:
**AuditAgent** reads a payment ledger and hunts three classic red flags —
duplicate payments (same vendor + amount + invoice paid twice), split payments
(several payments to one vendor on one day, each just under the Rp10,000,000
approval threshold), and round-amount payments posted on weekends.

It's a plain Python tool-calling loop (no framework) with four tools —
`summarize_ledger`, `find_duplicates`, `find_split_payments`,
`find_weekend_round_amounts` — running on Gemini 3.5 Flash-Lite via the Gemini API against a synthetic 187-row ledger with planted
anomalies. It finds all of them: a duplicated Rp4,750,000 invoice, three
payments of ~Rp9.8M to one vendor on one day (Rp29.5M total, each under the
threshold), and weekend round amounts.

## Demo

[FILL: link a short screen recording of `python3 bench.py` + the Sentry Agents
dashboard, or a working link. Required by the rules.]

## Code

[FILL: public repo link after pushing.]

## How I Traced My Agent with Sentry

Manual instrumentation with `sentry-sdk` 3.x, following the `gen_ai.*` span
conventions, because I wanted every layer visible:

- **Agent run** — one `gen_ai.invoke_agent` root span carrying run totals:
  input/output tokens, tool calls, tool errors, mode.
- **Model calls** — a `gen_ai.chat` span per call with
  `gen_ai.usage.input_tokens` / `output_tokens` from the API's usage field.
- **Tool calls** — a `gen_ai.execute_tool` span per tool with arguments,
  truncated result, result size in chars, and error status on failures.

```python
sentry_sdk.init(dsn=os.environ["SENTRY_DSN"], traces_sample_rate=1.0,
                release=f"audit-agent@{mode}",
                data_collection={"gen_ai": {"inputs": True, "outputs": True}})
```

I ran the agent in two configurations: `naive` (my first draft — a bloated
system prompt, and `summarize_ledger` returning **all 187 rows** into context)
and `tuned` (concise prompt, aggregated tool results only).

## What the Traces Showed

### Performance

| Mode | Input tokens | Output tokens | Tool calls | Latency |
|---|---|---|---|---|
| naive | 13,910 | 1,057 | 4 | 4.09s |
| tuned | 1,885 | 445 | 4 | 3.00s |

### What went wrong

In the naive trace, the `summarize_ledger` tool span carried a
23,771-character result (vs 239 chars tuned), and every subsequent `gen_ai.chat` span
re-paid for those rows as input tokens — the ledger was re-read on every step
even though the agent only needed aggregates. The second `gen_ai.chat` span alone burned 13,431 input tokens re-reading that ledger dump, vs 217-940 per chat span in the tuned run.

A second bug the traces (and a failing test) caught: `find_split_payments`
returned zero candidates on a ledger with an obvious planted split, because
small same-vendor-same-day transactions poisoned the "all payments just under
threshold" check. The tool span showed a clean `count: 0` — a silent wrong
answer, worse than an error.

### How I fixed it

1. `summarize_ledger` returns aggregates only; raw rows never enter context.
2. System prompt cut to the essentials.
3. Split detection filters to near-threshold payments before grouping.
4. Tool argument validation raises a clear error; the error is traced
   (`gen_ai.execute_tool` with error status) and fed back so the agent recovers
   instead of crashing.

Result: 7.4x fewer input tokens (13,910 -> 1,885), same findings.

## Traces and Screenshots

[FILL — REQUIRED: Sentry Agents dashboard (naive vs tuned runs), trace
waterfall of the naive run showing the fat tool span, one errored tool span.
Just naming Sentry doesn't count.]

## Bonus

- **Wasted tokens:** the naive mode's whole-ledger tool result — quantified above.
- **Broken tool calls:** none in the real run (0 tool errors in both modes); the traced-error path is covered by tests.
