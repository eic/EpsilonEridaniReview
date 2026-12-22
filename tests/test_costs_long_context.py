#!/usr/bin/env python3
"""The long-context tier is per request, never applied to a run's session totals.

A review run records usage summed over its whole agentic session (many API requests), so a total
above the 272K threshold says nothing about any single request. cost_from_window must price such
totals at the base window (as live billing in reviewers.run_codex does) and escalate only when the
caller passes per_request=True for one request's usage."""

import pathlib, sys

# costs.py imports `runner.pricing`, so the repository root (not runner/) must be importable.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
from runner import costs  # noqa: E402

WIN = {"effective": "2026-07-09", "input": 5.0, "output": 30.0, "cache_read": 0.5,
       "long_context": {"threshold": 272000, "input": 10.0, "output": 45.0, "cache_read": 1.0}}


def close(a, b):
    return abs(a - b) < 1e-9


def test_session_totals_above_threshold_use_base_rates():
    # 300K input (none cached) + 10K output, as a session total: base rates.
    assert close(costs.cost_from_window(WIN, 300_000, 0, 10_000), (300_000 * 5.0 + 10_000 * 30.0) / 1e6)


def test_cached_session_totals_use_base_cache_rate():
    # A real GPT-6.2 Sol session shape: 812,882 input of which 719,228 cached, 7,230 output.
    inp, cached, out = 812_882, 719_228, 7_230
    expected = ((inp - cached) * 5.0 + cached * 0.5 + out * 30.0) / 1e6
    assert close(costs.cost_from_window(WIN, inp, cached, out), expected)


def test_single_request_above_threshold_escalates_when_flagged():
    assert close(costs.cost_from_window(WIN, 300_000, 0, 10_000, per_request=True),
                 (300_000 * 10.0 + 10_000 * 45.0) / 1e6)


def test_single_request_below_threshold_stays_base():
    assert close(costs.cost_from_window(WIN, 100_000, 0, 1_000, per_request=True),
                 (100_000 * 5.0 + 1_000 * 30.0) / 1e6)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_") and callable(v)]
    for t in tests:
        t()
        print(f"ok  {t.__name__}")
    print(f"\nall {len(tests)} long-context checks passed")
