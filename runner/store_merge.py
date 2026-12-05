#!/usr/bin/env python3
"""Three-way merge of the review store's ledger.json, for concurrent CI review rounds.

CI review rounds run concurrently, one per PR (review.yml's concurrency group is per PR), and
every round commits the shared reviews-branch store. Round-specific files (reviews/<pr>/...,
outbox records, content-addressed blobs) never collide, but ledger.json is one file that every
round rewrites. When the store push is rejected because another round got there first, the
persist step rebases this round's commit onto the new tip and resolves ledger.json here:

- "days" (USD spent per UTC day, summed across PRs): theirs plus this round's own spend
  (ours - base), so no round's spend is lost or double-counted.
- every other mapping ("prs" and any future top-level object): per key, take ours where this
  round changed it relative to base, otherwise theirs. A round only touches its own PR's record.
- a non-mapping top-level value: ours if this round changed it, otherwise theirs.

    store_merge.py BASE OURS THEIRS > merged.json     (a missing BASE file means {})
"""
import json
import pathlib
import sys


def _merge_days(base, ours, theirs):
    out = dict(theirs)
    for day, spent in ours.items():
        delta = spent - base.get(day, 0.0)
        if delta:
            out[day] = round(theirs.get(day, 0.0) + delta, 6)
    return out


def _merge_keys(base, ours, theirs):
    out = dict(theirs)
    for key in dict.fromkeys([*ours, *base]):
        if key not in ours:
            if key in base and base[key] == theirs.get(key):
                out.pop(key, None)  # deleted by us and untouched by them
        elif ours[key] != base.get(key):
            out[key] = ours[key]
    return out


def merge_ledgers(base, ours, theirs):
    """Merge two descendants of `base`; see the module docstring for the rules."""
    out = {}
    for key in dict.fromkeys([*theirs, *ours, *base]):  # stable order: theirs first, as on disk
        b, o, t = base.get(key), ours.get(key), theirs.get(key)
        if key == "days":
            out[key] = _merge_days(b or {}, o or {}, t or {})
        elif isinstance(o, dict) or isinstance(t, dict):
            out[key] = _merge_keys(b or {}, o or {}, t or {})
        elif key in ours and o != b:
            out[key] = o
        elif key in theirs:
            out[key] = t
    return out


def _load(path):
    p = pathlib.Path(path)
    return json.loads(p.read_text()) if p.exists() and p.stat().st_size else {}


def main(argv):
    if len(argv) != 4:
        print(__doc__.strip().splitlines()[-1].strip(), file=sys.stderr)
        return 2
    base, ours, theirs = (_load(p) for p in argv[1:])
    print(json.dumps(merge_ledgers(base, ours, theirs), indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
