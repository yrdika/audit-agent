"""Ledger tools for the audit agent. Pure stdlib, deterministic."""
import csv, json
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "data" / "ledger.csv"

def _rows():
    with open(DATA, newline="") as f:
        return list(csv.DictReader(f))

def summarize_ledger(include_rows: bool = False) -> dict:
    rows = _rows()
    total = sum(float(r["amount_idr"]) for r in rows)
    by_vendor = Counter(r["vendor"] for r in rows)
    out = {"rows": len(rows), "total_idr": total,
           "vendors": dict(by_vendor.most_common()),
           "date_range": [min(r["date"] for r in rows), max(r["date"] for r in rows)]}
    if include_rows:  # naive mode: dump everything into context (the waste we trace)
        out["all_rows"] = rows
    return out

def find_duplicates() -> dict:
    rows = _rows()
    key = lambda r: (r["vendor"], r["amount_idr"], r["invoice_no"])
    groups = defaultdict(list)
    for r in rows:
        groups[key(r)].append(r["txn_id"])
    dups = [{"vendor": k[0], "amount_idr": float(k[1]), "invoice_no": k[2], "txn_ids": v}
            for k, v in groups.items() if len(v) > 1]
    return {"duplicate_groups": dups, "count": len(dups)}

def find_split_payments(threshold_idr: float = 10_000_000) -> dict:
    """Same vendor+day, each txn just under approval threshold, sum over it."""
    if not isinstance(threshold_idr, (int, float)) or threshold_idr <= 0:
        raise ValueError("threshold_idr must be a positive number, e.g. 10000000")
    rows = _rows()
    groups = defaultdict(list)
    for r in rows:
        if float(r["amount_idr"]) < threshold_idr:
            groups[(r["vendor"], r["date"])].append(r)
    hits = []
    for (vendor, day), rs in groups.items():
        rs = [r for r in rs if float(r["amount_idr"]) > threshold_idr * 0.8]
        total = sum(float(r["amount_idr"]) for r in rs)
        if len(rs) >= 2 and total >= threshold_idr:
            hits.append({"vendor": vendor, "date": day, "txns": [r["txn_id"] for r in rs],
                         "each_idr": [float(r["amount_idr"]) for r in rs], "total_idr": total})
    return {"threshold_idr": threshold_idr, "split_payment_candidates": hits, "count": len(hits)}

def find_weekend_round_amounts() -> dict:
    rows = _rows()
    hits = []
    for r in rows:
        d = date.fromisoformat(r["date"])
        amt = float(r["amount_idr"])
        if d.weekday() >= 5 and amt >= 1_000_000 and amt % 1_000_000 == 0:
            hits.append({"txn_id": r["txn_id"], "date": r["date"], "vendor": r["vendor"], "amount_idr": amt})
    return {"weekend_round_amounts": hits, "count": len(hits)}

TOOLS = {
    "summarize_ledger": (summarize_ledger, "Row count, total, vendors, date range of the ledger."),
    "find_duplicates": (find_duplicates, "Same vendor+amount+invoice paid more than once."),
    "find_split_payments": (find_split_payments, "Same vendor+day payments each just under an approval threshold (arg: threshold_idr)."),
    "find_weekend_round_amounts": (find_weekend_round_amounts, "Round-amount payments posted on weekends."),
}

def tool_schemas():
    return [{"type": "function", "function": {"name": n, "description": d,
             "parameters": {"type": "object", "properties":
                 {"threshold_idr": {"type": "number"}} if n == "find_split_payments" else {},
                 "required": []}}} for n, (_, d) in TOOLS.items()]

def run_tool(name: str, args: dict, naive: bool = False) -> str:
    fn, _ = TOOLS[name]
    if name == "summarize_ledger":
        result = fn(include_rows=naive)
    elif name == "find_split_payments":
        result = fn(**{k: v for k, v in args.items() if k == "threshold_idr"})
    else:
        result = fn()
    return json.dumps(result)
