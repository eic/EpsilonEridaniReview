#!/usr/bin/env python3
"""The codex reviewer's reasoning effort is opt-in.

Unset, run_codex passes no effort (codex keeps its per-model default) and the run records None, as
before. EPSILONERIDANI_CODEX_EFFORT passes it as `-c model_reasoning_effort=<effort>` and records it,
so an A/B arm against the production Claude reviewer (CLAUDE_EFFORT, default high) can match it."""

import importlib, os, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "runner"))
import pricing, reviewers  # noqa: E402

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


def codex_argv(model="gpt-6.2-sol"):
    seen = {}

    class R:
        returncode, stdout, stderr = 0, "", ""

    orig = reviewers.sh
    reviewers.sh = lambda argv, **kw: (seen.update(argv=list(argv)), R)[1]
    try:
        try:
            reviewers.run_codex("prompt", ".", model, {})
        except Exception:
            pass  # parsing the fake empty output may fail; only the argv matters here
    finally:
        reviewers.sh = orig
    return seen.get("argv", [])


def reload_with(value):
    if value is None:
        os.environ.pop("EPSILONERIDANI_CODEX_EFFORT", None)
    else:
        os.environ["EPSILONERIDANI_CODEX_EFFORT"] = value
    importlib.reload(pricing); importlib.reload(reviewers)


def main():
    reload_with(None)
    argv = codex_argv()
    check("unset: no model_reasoning_effort is passed",
          not any(str(x).startswith("model_reasoning_effort=") for x in argv))
    check("unset: the codex run records no effort", reviewers.run_effort("codex", "gpt-6.2-sol") is None)
    check("the model is still passed with -m", "-m" in argv and argv[argv.index("-m") + 1] == "gpt-6.2-sol")

    reload_with("high")
    argv = codex_argv()
    check("set: -c model_reasoning_effort=high is passed",
          "model_reasoning_effort=high" in argv and argv[argv.index("model_reasoning_effort=high") - 1] == "-c")
    check("set: the codex run records it", reviewers.run_effort("codex", "gpt-6.2-sol") == "high")

    reload_with("   ")
    check("a whitespace-only override counts as unset",
          not any(str(x).startswith("model_reasoning_effort=") for x in codex_argv()))

    check("gpt-6.2-sol is priced", "gpt-6.2-sol" in pricing.PRICES)
    reload_with(None)

    print("FAIL" if fails else "PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
