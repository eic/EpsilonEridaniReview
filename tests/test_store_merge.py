#!/usr/bin/env python3
"""Tests for runner/store_merge.py, the ledger merge used when concurrent CI review rounds race to
push the reviews-branch store.

Run: python3 tests/test_store_merge.py   (exit 0 = pass, 1 = fail)
"""
import json
import pathlib
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "runner"))
from store_merge import merge_ledgers  # noqa: E402

FAILS = []


def check(name, got, want):
    if got != want:
        FAILS.append(f"{name}: got {got!r}, want {want!r}")


BASE = {"days": {"2026-12-05": 3.0},
        "prs": {"1": {"rounds": [1]}, "2": {"rounds": [1]}}}

# Two rounds on different PRs, both starting from BASE: A reviews #1 for $2, B reviews #2 for $5.
OURS = {"days": {"2026-12-05": 5.0},
        "prs": {"1": {"rounds": [1, 2]}, "2": {"rounds": [1]}}}
THEIRS = {"days": {"2026-12-05": 8.0},
          "prs": {"1": {"rounds": [1]}, "2": {"rounds": [1, 2]}}}

m = merge_ledgers(BASE, OURS, THEIRS)
check("spend is summed, not overwritten", m["days"], {"2026-12-05": 10.0})
check("each PR keeps its own round", m["prs"], {"1": {"rounds": [1, 2]}, "2": {"rounds": [1, 2]}})
check("merge is symmetric", merge_ledgers(BASE, THEIRS, OURS), m)

# A new UTC day, a new PR, and a first-ever ledger (no base).
m = merge_ledgers({}, {"days": {"d2": 1.5}, "prs": {"9": {"rounds": [1]}}},
                  {"days": {"d1": 4.0}, "prs": {"7": {"rounds": [1]}}})
check("days from both sides", m["days"], {"d1": 4.0, "d2": 1.5})
check("new PRs from both sides", sorted(m["prs"]), ["7", "9"])

# Rounds that spent nothing leave theirs untouched; float noise is rounded like Ledger.set_spent.
m = merge_ledgers({"days": {"d": 0.1}}, {"days": {"d": 0.1}}, {"days": {"d": 0.2}})
check("no own spend keeps theirs", m["days"], {"d": 0.2})
m = merge_ledgers({"days": {"d": 0.1}}, {"days": {"d": 0.3}}, {"days": {"d": 0.2}})
check("rounded sum", m["days"], {"d": 0.4})

# A scalar top-level key: ours only if we changed it.
check("scalar unchanged by us", merge_ledgers({"v": 1}, {"v": 1}, {"v": 2})["v"], 2)
check("scalar changed by us", merge_ledgers({"v": 1}, {"v": 3}, {"v": 2})["v"], 3)

# CLI: a missing BASE file is an empty base.
with tempfile.TemporaryDirectory() as d:
    d = pathlib.Path(d)
    (d / "ours.json").write_text(json.dumps({"days": {"d": 1.0}, "prs": {}}))
    (d / "theirs.json").write_text(json.dumps({"days": {"d": 2.0}, "prs": {}}))
    out = subprocess.run([sys.executable, str(HERE.parent / "runner" / "store_merge.py"),
                          str(d / "missing.json"), str(d / "ours.json"), str(d / "theirs.json")],
                         capture_output=True, text=True, check=True).stdout
    check("cli", json.loads(out), {"days": {"d": 3.0}, "prs": {}})

if FAILS:
    print("\n".join(FAILS))
    sys.exit(1)
print("test_store_merge: ok")
