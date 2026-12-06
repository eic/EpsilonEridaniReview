#!/usr/bin/env python3
"""The claude CLI reviewer always runs at an explicit reasoning effort.

Claude Code's default effort is per model (Opus 5: high, Opus 5.5: medium), so a review that leaves
it to the CLI silently loses depth on a model bump. run_claude must pass `--effort`, default `high`,
overridable with EPSILONERIDANI_CLAUDE_EFFORT; the default reviewer model is Opus 5.5 and priced."""

import importlib, os, pathlib, sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "runner"))
import pricing, reviewers  # noqa: E402

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


def effort_in_argv(model="claude-opus-5-5"):
    seen = {}

    class R:
        returncode, stdout, stderr = 0, "", ""

    orig = reviewers.sh
    reviewers.sh = lambda argv, **kw: (seen.update(argv=list(argv)), R)[1]
    try:
        reviewers.run_claude("prompt", ".", model, {})
    finally:
        reviewers.sh = orig
    argv = seen["argv"]
    return argv[argv.index("--effort") + 1] if "--effort" in argv else None


def main():
    os.environ.pop("EPSILONERIDANI_CLAUDE_EFFORT", None)
    importlib.reload(pricing); importlib.reload(reviewers)
    check("default reviewer model is claude-opus-5-5", pricing.CLAUDE_MODEL == "claude-opus-5-5")
    check("the default reviewer model is priced", pricing.CLAUDE_MODEL in pricing.PRICES)
    check("run_claude passes --effort high by default", effort_in_argv() == "high")
    check("...for the sonnet arm too", effort_in_argv(pricing.SONNET_MODEL) == "high")

    os.environ["EPSILONERIDANI_CLAUDE_EFFORT"] = "xhigh"
    importlib.reload(pricing); importlib.reload(reviewers)
    check("EPSILONERIDANI_CLAUDE_EFFORT overrides it", effort_in_argv() == "xhigh")

    os.environ["EPSILONERIDANI_CLAUDE_EFFORT"] = "   "
    importlib.reload(pricing); importlib.reload(reviewers)
    check("a whitespace-only override falls back to high", effort_in_argv() == "high")
    os.environ.pop("EPSILONERIDANI_CLAUDE_EFFORT", None)

    print("FAIL" if fails else "PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
