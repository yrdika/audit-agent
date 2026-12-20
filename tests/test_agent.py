from audit_agent.tools import find_duplicates, find_split_payments, find_weekend_round_amounts
from audit_agent.agent import run_agent

def test_planted_anomalies_found():
    assert find_duplicates()["count"] >= 1
    assert find_split_payments()["count"] >= 1
    assert find_weekend_round_amounts()["count"] >= 2

def test_broken_tool_arg():
    try:
        find_split_payments(threshold_idr="ten million"); assert False
    except ValueError: pass

def test_mock_run_naive_burns_more_tokens():
    naive = run_agent("audit", "naive", mock=True)
    tuned = run_agent("audit", "tuned", mock=True)
    assert naive["tool_calls"] == tuned["tool_calls"] == 4
    assert naive["input_tokens"] > tuned["input_tokens"] * 2
