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
    if judge is None:
        return False, "no recorded judge"
    # Scoreboard metadata is untrusted input: anything but an object of strings is refused, never
    # raised on (an exception here would abort the sweep for every later PR).
    if not isinstance(judge, dict):
        return False, "malformed judge record"
    provider, model, effort = judge.get("provider"), judge.get("model"), judge.get("effort")
    if not provider and not model:
        return False, "no recorded judge"
    if not isinstance(provider, str) or not isinstance(model, str) or not provider or not model:
        return False, "malformed judge record"
    if effort is not None and not isinstance(effort, str):
        return False, f"{provider}/{model} with a malformed effort"
    effort = effort or policy["legacy_effort"].get(model)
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
    judges = judges if isinstance(judges, dict) else {}
    for r in candidates:
        if states.get(r) != "green":
            continue
        ok, why = judge_accepted(judges.get(r), policy)
        if not ok:
            out[r] = why
    return out


def accepted_providers(providers, runners, effort_of):
    """The providers in this run whose runner (provider, model, effort) is accepted, in order."""
    return [p for p in providers
            if judge_accepted({"provider": p, "model": runners[p][1],
                               "effort": effort_of(p, runners[p][1])})[0]]


def judge_of(cf):
    """A case file's judge (the run that produced its verdict), as stored on the scoreboard."""
    cf = cf or {}
    return {k: cf.get(k) for k in ("provider", "model", "effort", "run_id") if cf.get(k)}


def describe(bad):
    return "; ".join(f"{r}: {why}" for r, why in sorted(bad.items()))
