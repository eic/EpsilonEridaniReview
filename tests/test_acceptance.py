#!/usr/bin/env python3
"""Only approvals from accepted reviewers count toward auto-merge (runner/accepted_reviewers.json).

- the policy: provider + exact model + minimum effort; legacy runs (no recorded effort) take the
  policy's legacy_effort for their model;
- the scoreboard merge gate refuses a green from Haiku/Sonnet/a local model/a low effort, but
  adverse verdicts from any reviewer still block (an all-green board is still required);
- scoreboards that predate the `judges` meta field fall back to the rendered judge column;
- the engine's own merge decision applies the same rule, and the scoreboard says what is not counted;
- runs record the effort they were launched at."""

import json, pathlib, sys, tempfile, types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "runner"))
import acceptance, merge_from_scoreboard as mfs, render, reviewers  # noqa: E402
from pricing import CLAUDE_EFFORT  # noqa: E402

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


def J(provider, model, effort=None):
    return {k: v for k, v in (("provider", provider), ("model", model), ("effort", effort)) if v}


MB, HEAD = "a" * 40, "deadbee"
REQ = sorted(mfs.DEFAULT_RUBRICS)
DIFF = {"EpsilonEridani/Foo.lean"}
GREEN = {r: "green" for r in REQ}


def board(judges, states=GREEN, table=None):
    meta = {"head_sha": HEAD, "states": states, "merge_base_sha": MB, "mode": "commit"}
    if judges is not None:
        meta["judges"] = judges
    body = "<!--epsiloneridani-scoreboard-->\n" + (table or "") + \
           "\n<!--epsiloneridani-meta:v1 " + json.dumps(meta) + "-->"
    return [{"body": body, "updated_at": "2026-12-06T00:00:00Z"}]


def decide(comments):
    return mfs.decide_from_comments(comments, HEAD, REQ, DIFF, "SUCCESS", "", scope="SUCCESS",
                                    merge_base_sha=MB)


def test_policy():
    ok = lambda j: acceptance.judge_accepted(j)[0]
    check("opus 5.5 at high is accepted", ok(J("claude", "claude-opus-5-5", "high")))
    check("opus 5.5 at xhigh is accepted", ok(J("claude", "claude-opus-5-5", "xhigh")))
    check("opus 5.5 at medium is NOT accepted", not ok(J("claude", "claude-opus-5-5", "medium")))
    check("opus 5.6 at high is accepted", ok(J("claude", "claude-opus-5-6", "high")))
    check("opus 5.6 at max is accepted", ok(J("claude", "claude-opus-5-6", "max")))
    check("opus 5.6 at medium is NOT accepted", not ok(J("claude", "claude-opus-5-6", "medium")))
    check("opus 5.6 without a recorded effort is NOT accepted (no legacy runs)", not ok(J("claude", "claude-opus-5-6")))
    check("opus 5 at high is accepted", ok(J("claude", "claude-opus-5", "high")))
    for m in ("claude-fable-5", "claude-fable-5-1", "claude-fable-5-2"):
        check(f"{m} at high is accepted", ok(J("claude", m, "max")))
    check("codex gpt-5.6-sol is accepted (effort not set by the engine)", ok(J("codex", "gpt-5.6-sol")))
    check("codex gpt-6.2-sol at high is accepted", ok(J("codex", "gpt-6.2-sol", "high")))
    check("codex gpt-6.2-sol at xhigh is accepted", ok(J("codex", "gpt-6.2-sol", "xhigh")))
    check("codex gpt-6.2-sol at medium is NOT accepted", not ok(J("codex", "gpt-6.2-sol", "medium")))
    check("codex gpt-6.2-sol without a recorded effort is NOT accepted", not ok(J("codex", "gpt-6.2-sol")))
    check("gpt-6.2-sol through another provider is NOT accepted", not ok(J("kiro", "gpt-6.2-sol", "high")))
    check("haiku is NOT accepted", not ok(J("claude", "claude-haiku-4-5", "high")))
    check("the sonnet arm is NOT accepted", not ok(J("sonnet", "claude-sonnet-4-6", "high")))
    check("a local model is NOT accepted", not ok(J("local", "glm-5")))
    check("codex on another model is NOT accepted", not ok(J("codex", "gpt-5.6-terra")))
    check("legacy opus 5 run (no effort) is accepted as high", ok(J("claude", "claude-opus-5")))
    check("legacy opus 5.5 run (no effort) is accepted as high", ok(J("claude", "claude-opus-5-5")))
    check("an unrecorded judge is NOT accepted", not ok({}))


def test_malformed_judges():
    # Scoreboard metadata is untrusted: malformed judges are refused, never raised on.
    for bad in ("claude/claude-opus-5", ["claude", "claude-opus-5"], 42,
                {"provider": ["claude"], "model": "claude-opus-5"},
                {"provider": "claude", "model": {"id": "claude-opus-5"}},
                {"provider": "claude", "model": "claude-opus-5-5", "effort": 3}):
        try:
            ok, why = acceptance.judge_accepted(bad)
            check(f"malformed judge {bad!r} is refused", not ok and why)
        except Exception as e:  # noqa: BLE001
            check(f"malformed judge {bad!r} is refused, not raised ({e!r})", False)
    good = {r: J("claude", "claude-opus-5-5", "high") for r in REQ}
    for judges in (dict(good, correctness="claude/claude-opus-5"), ["not", "a", "map"], "x"):
        try:
            d = decide(board(judges))
            check(f"gate refuses a board with judges={str(judges)[:40]!r}", not d["merge"])
        except Exception as e:  # noqa: BLE001
            check(f"gate does not raise on judges={str(judges)[:40]!r} ({e!r})", False)


def test_gate():
    good = {r: J("claude", "claude-opus-5-5", "high") for r in REQ}
    check("all greens from accepted judges merge", decide(board(good))["merge"])
    weak = dict(good, correctness=J("claude", "claude-haiku-4-5", "high"))
    d = decide(board(weak))
    check("one haiku green blocks the merge", not d["merge"] and not d["review_safe"])
    check("...and the reason names it", "correctness" in d["reason"] and "haiku" in d["reason"])
    low = dict(good, naming=J("claude", "claude-opus-5-5", "low"))
    check("a low-effort green blocks the merge", not decide(board(low))["merge"])
    missing = {r: good[r] for r in REQ[1:]}
    check("a green with no recorded judge blocks (fail closed)", not decide(board(missing))["merge"])
    # Adverse verdicts from an unaccepted reviewer still block: the board is not all-green.
    states = dict(GREEN, scope="blocking_request")
    adverse = dict(good, scope=J("local", "glm-5"))
    check("an unaccepted reviewer's adverse verdict still blocks", not decide(board(adverse, states))["merge"])
    # Old scoreboards: no `judges` meta, judges read from the rendered judge column.
    rows = "\n".join(f"| ✅ | [{r}](u) | approved | `claude/claude-opus-5` | ok |" for r in REQ)
    check("legacy board judged by opus 5 still merges", decide(board(None, table=rows))["merge"])
    rows_weak = rows.replace("[reuse](u) | approved | `claude/claude-opus-5`",
                             "[reuse](u) | approved | `sonnet/claude-sonnet-4-6`")
    check("legacy board with a sonnet green does not", not decide(board(None, table=rows_weak))["merge"])


def test_engine_and_render():
    cf_ok = {"verdict": "approve", "approved_sha": HEAD, "provider": "claude",
             "model": "claude-opus-5-5", "effort": "high", "rubric": "correctness"}
    cf_bad = dict(cf_ok, model="claude-haiku-4-5", rubric="reuse")
    state_map = {"correctness": cf_ok, "reuse": cf_bad}
    md = render.render_scoreboard(["correctness", "reuse"], state_map, HEAD, "x", "")
    meta = mfs.parse_meta(md)
    check("scoreboard meta carries each rubric's judge",
          meta["judges"]["reuse"]["model"] == "claude-haiku-4-5" and meta["judges"]["correctness"]["effort"] == "high")
    check("scoreboard says which approval is not counted", "Not counted toward auto-merge" in md and "reuse" in md)
    md_ok = render.render_scoreboard(["correctness"], {"correctness": cf_ok}, HEAD, "x", "")
    check("no warning when every approval is accepted", "Not counted" not in md_ok)

    import review
    with tempfile.NamedTemporaryFile("w", suffix=".z", delete=False) as f:
        f.write("EpsilonEridani/Foo.lean\0")
    a = types.SimpleNamespace(paths_file=f.name, merge_path_prefix="EpsilonEridani/", merge_allow_file=None,
                              bump_guard="", ci_build="SUCCESS", scope="SUCCESS")
    states = {"correctness": "green", "reuse": "green"}
    ok, why = review.merge_decision(a, states, ["correctness", "reuse"], True, HEAD, state_map)
    check("engine merge decision refuses an unaccepted green", not ok and "reuse" in why)
    ok, _ = review.merge_decision(a, {"correctness": "green"}, ["correctness"], True, HEAD,
                                  {"correctness": cf_ok})
    check("...and allows accepted greens", ok)


def test_effort_recorded():
    check("claude runs record the claude effort", reviewers.run_effort("claude", "claude-opus-5-5") == CLAUDE_EFFORT)
    check("codex runs record no effort (the engine sets none)", reviewers.run_effort("codex", "gpt-5.6-sol") is None)
    meta = render.run_meta({"provider": "claude", "model": "claude-opus-5-5", "effort": "high",
                            "verdict_obj": {"verdict": "approve"}})
    check("run meta carries effort", meta.get("effort") == "high")


def main():
    test_policy()
    test_malformed_judges()
    test_gate()
    test_engine_and_render()
    test_effort_recorded()
    print("FAIL" if fails else "PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
