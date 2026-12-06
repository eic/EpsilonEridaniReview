"""epsiloneridani-review acceptance — whose approvals count toward auto-merge.

A rubric that is green on HEAD counts for the merge gate only if the run that approved it used a
reviewer listed in accepted_reviewers.json (provider, exact model, minimum reasoning effort).
Adverse verdicts from any reviewer still count, so an unlisted reviewer (Haiku, Sonnet, a local
model, a low effort) can block a PR but never make it mergeable on its own.

Run as a script (runner/ on sys.path), so imports are flat siblings, not package-relative."""

import json, pathlib

POLICY_PATH = pathlib.Path(__file__).resolve().parent / "accepted_reviewers.json"
EFFORTS = ("low", "medium", "high", "xhigh", "max")


def load_policy(path=POLICY_PATH):
    d = json.loads(pathlib.Path(path).read_text())
    return {"accepted": d.get("accepted") or [], "legacy_effort": d.get("legacy_effort") or {}}


POLICY = load_policy()


def _rank(effort):
    return EFFORTS.index(effort) if effort in EFFORTS else -1


def judge_accepted(judge, policy=None):
    """(ok, why) for one judge {provider, model, effort}. A judge with no recorded effort takes the
    policy's legacy_effort for its model (runs recorded before effort was stamped)."""
    policy = policy or POLICY
    judge = judge or {}
    provider, model = judge.get("provider"), judge.get("model")
    if not provider or not model:
        return False, "no recorded judge"
    effort = judge.get("effort") or policy["legacy_effort"].get(model)
    for entry in policy["accepted"]:
        if entry.get("provider") != provider or entry.get("model") != model:
            continue
        need = entry.get("min_effort")
        if need is None or _rank(effort) >= _rank(need):
            return True, ""
        return False, f"{provider}/{model} at effort {effort or 'unrecorded'} (needs {need})"
    return False, f"{provider}/{model} is not an accepted reviewer"


def unaccepted_greens(states, judges, candidates, policy=None):
    """{rubric: why} for every candidate that is green but whose approving judge is not accepted."""
    out = {}
    for r in candidates:
        if states.get(r) != "green":
            continue
        ok, why = judge_accepted((judges or {}).get(r), policy)
        if not ok:
            out[r] = why
    return out


def judge_of(cf):
    """A case file's judge (the run that produced its verdict), as stored on the scoreboard."""
    cf = cf or {}
    return {k: cf.get(k) for k in ("provider", "model", "effort", "run_id") if cf.get(k)}


def describe(bad):
    return "; ".join(f"{r}: {why}" for r, why in sorted(bad.items()))
