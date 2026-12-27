#!/usr/bin/env python3
"""--search-tools: opt-in declaration-search tools (MCP) for a Claude reviewer, for testing.

The reviewer's tool set is a security property (test_reviewer_no_shell.py), so this pins what the
opt-in may and may not change:

  A. Off (the default), run_claude's argv names no MCP config and grants no MCP tool, and
     --strict-mcp-config keeps the CLI from loading any other server (the account's claude.ai
     connectors).
  B. On, the built-in set (--tools) is still exactly Read/Grep/Glob; --allowedTools gains only the
     tools the file lists; the servers are exactly the file's (--strict-mcp-config); nothing bypasses
     permissions; the MCP config handed to the CLI carries only validated fields.
  C. A file that grants anything but mcp__<server>__<tool> of its own servers is refused: a built-in
     tool, another server's tool, a relative command, a non-stdio server, no tool list.
  D. The tool trace never records a query (model-chosen text read from an untrusted diff), counts
     calls per tool past the trace cap, buckets unexpected names, and records whether each server
     started.
  E. In the engine, only the named rubrics' Claude reviewers get the tools and the hint; the prompt
     up to the rubric's angle is byte-identical with and without; --auto-merge refuses the flag.
  F. In the CLI, the flag needs --shadow or --fresh, is refused with --post, and reaches the engine
     only when set.

Exit 0 = all assertions hold; 1 = a mismatch.
"""

import contextlib
import io
import json
import os
import pathlib
import re
import sys
import tempfile
import types
from unittest.mock import patch

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "runner"))
import cli  # noqa: E402
import review  # noqa: E402
import reviewers  # noqa: E402

fails = 0
SECRET = "sk-ant-SECRET-0123456789"
GOOD = {
    "mcpServers": {
        "loogle": {"command": "/opt/search/bin/lean-lsp-mcp", "args": ["--loogle-local"],
                   "env": {"LEAN_LOOGLE_LOCAL_ONLY": "1"}, "note": "dropped"},
        "leanexplore": {"command": "/opt/search/bin/lean-explore",
                        "args": ["mcp", "serve", "--backend", "local", "--data-dir", "/srv/index"]},
    },
    "allowedTools": ["mcp__loogle__lean_loogle", "mcp__leanexplore__search"],
}


def check(name, cond, detail=""):
    global fails
    fails += not cond
    print(f"  [{'OK ' if cond else 'FAIL'}] {name}" + ("" if cond else f"  {detail!r}"))


def write(tmp, name, doc):
    p = pathlib.Path(tmp) / name
    p.write_text(doc if isinstance(doc, str) else json.dumps(doc))
    return str(p)


def captured_argv(search=None):
    seen = {}

    class R:
        returncode, stdout, stderr = 0, "", ""

    orig = reviewers.sh
    reviewers.sh = lambda argv, **kw: (seen.update(argv=list(argv)), R)[1]
    try:
        if search is None:
            reviewers.run_claude("prompt", ".", "claude-opus-5", {})
        else:
            reviewers.run_claude("prompt", ".", "claude-opus-5", {}, search=search)
    finally:
        reviewers.sh = orig
    return seen["argv"]


def flag_values(argv, flag):
    if flag not in argv:
        return None
    out = []
    for tok in argv[argv.index(flag) + 1:]:
        if tok.startswith("--"):
            break
        out.append(tok)
    return out


def refused(tmp, what, doc):
    try:
        reviewers.load_search_tools(write(tmp, "bad.json", doc))
    except ValueError as e:
        check(f"refused: {what}", "search tools file" in str(e), str(e))
    else:
        check(f"refused: {what}", False, "accepted")


def engine(tmp, extra, runner, store=None):
    """Run the engine once; `engine.store` is then the store it used (a new one unless given)."""
    d = pathlib.Path(tempfile.mkdtemp(prefix="search-tools-", dir=tmp))
    rd = d / "rubrics"; rd.mkdir()
    (rd / "_common.md").write_text("common rubric preamble\n")
    for r in ("correctness", "reuse", "scope"):
        (rd / f"{r}.md").write_text(f"ANGLE:{r}\nreview angle for {r}\n")
    (d / "diff.txt").write_text("diff --git a/code/x.lean b/code/x.lean\n+x\n")
    engine.store = pathlib.Path(store) if store else d / "store"
    engine.store.mkdir(exist_ok=True)
    engine.plan = d / "plan.json"
    argv = ["review", "--pr", "1", "--repo", "Owner/Repo", "--rubrics", "correctness,reuse,scope",
            "--rubrics-dir", str(rd), "--tool-cwd", str(d / "code"), "--diff-file", str(d / "diff.txt"),
            "--store", str(engine.store), "--head-sha", "b" * 40, "--mode", "manual",
            "--post-plan-file", str(engine.plan), "--auth", "subscription", "--no-post", "--providers", "claude", "--jobs", "1", *extra]
    code, err = None, io.StringIO()
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(sys, "argv", argv))
        stack.enter_context(patch.object(review, "run_claude", runner))
        stack.enter_context(patch.object(review, "reviewer_env", lambda p, k, s=False: ({}, None)))
        stack.enter_context(patch.object(review, "cleanup_rev_home", lambda home: None))
        stack.enter_context(patch.object(review, "sweep_rev_homes", lambda *a, **k: None))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        stack.enter_context(contextlib.redirect_stderr(err))
        try:
            review.main()
        except SystemExit as e:
            code = e.code
    return code, err.getvalue()


def cli_run(tmp, flags, env=None):
    """Run cli.main up to the engine call. Returns (engine argv or None, exit message or None)."""
    class EngineCalled(Exception):
        def __init__(self, cmd):
            self.cmd = cmd

    def fake_run(cmd, **kwargs):
        if len(cmd) > 1 and pathlib.Path(cmd[1]).name == "review.py":
            raise EngineCalled(cmd)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    work = tempfile.mkdtemp(prefix="cli-", dir=tmp)
    argv = ["epsiloneridani-review", "1", "--reviewer", "claude", "--no-upstream", "--workdir", work,
            "--submitted-by", "test-reviewer", *flags]
    if "--fresh" not in flags and "--store" not in flags:
        argv += ["--store", work + "/store"]  # never the operator's real store; --fresh has its own
    environ = {k: v for k, v in os.environ.items() if k != "EPSILONERIDANI_REVIEW_SEARCH_MCP"} | (env or {})
    with contextlib.ExitStack() as stack:
        stack.enter_context(patch.object(sys, "argv", argv))
        stack.enter_context(patch.dict(os.environ, environ, clear=True))
        stack.enter_context(patch.object(cli, "run", fake_run))
        stack.enter_context(patch.object(cli, "need"))
        stack.enter_context(patch.object(cli.shutil, "which",
                                         side_effect=lambda n: "/bin/claude" if n == "claude" else None))
        stack.enter_context(patch.object(cli.subprocess, "run", return_value=types.SimpleNamespace(
            returncode=0, stdout=b"diff --git a/x.lean b/x.lean\n+x\n", stderr=b"")))
        stack.enter_context(patch.object(cli, "resolve_repo_dir",
                                         return_value=pathlib.Path(cli.__file__).resolve().parent.parent))
        stack.enter_context(patch.object(cli, "pr_ref_oids", return_value=("a" * 40, "b" * 40)))
        stack.enter_context(patch.object(cli, "gh_json", return_value={}))
        stack.enter_context(patch.object(cli, "fetch_thread_replies", return_value={}))
        stack.enter_context(patch.object(cli, "rubrics_repo_sha", return_value=("c" * 40, False)))
        stack.enter_context(patch.object(cli, "merge_base_sha", return_value="b" * 40))
        err = stack.enter_context(contextlib.redirect_stderr(io.StringIO()))
        stack.enter_context(contextlib.redirect_stdout(io.StringIO()))
        try:
            cli.main()
        except EngineCalled as call:
            return call.cmd, None
        except SystemExit as e:
            return None, f"{e.code} {err.getvalue()}"
    return None, "engine not called"


def main():
    tmp = tempfile.mkdtemp(prefix="search-tools-test-")
    good = write(tmp, "good.json", GOOD)

    print("A. off: no MCP server at all")
    base = captured_argv()
    check("no --mcp-config", "--mcp-config" not in base)
    check("--strict-mcp-config: not even the account's connectors", "--strict-mcp-config" in base)
    check("no MCP tool granted", not any(t.startswith("mcp__") for t in base))

    print("B. on: only the listed tools are added")
    search = reviewers.load_search_tools(good)
    argv = captured_argv(search)
    check("built-in set unchanged", flag_values(argv, "--tools") == list(reviewers._REVIEW_TOOLS),
          flag_values(argv, "--tools"))
    check("grants = the three + the listed tools",
          flag_values(argv, "--allowedTools") == [*reviewers._REVIEW_TOOLS, *GOOD["allowedTools"]],
          flag_values(argv, "--allowedTools"))
    check("exactly the file's servers", "--strict-mcp-config" in argv)
    conf = flag_values(argv, "--mcp-config")
    check("one MCP config value", conf is not None and len(conf) == 1, conf)
    servers = json.loads(conf[0])["mcpServers"]
    check("both servers", sorted(servers) == ["leanexplore", "loogle"], sorted(servers))
    check("only validated fields reach the CLI",
          all(set(s) == {"command", "args", "env"} for s in servers.values()), servers)
    check("no permission bypass", "--dangerously-skip-permissions" not in argv and "--permission-mode" not in argv)
    check("the rest of the argv is the default one", argv[:len(base)] == base)
    check("recorded names", (search["servers"], search["tools"]) == (["leanexplore", "loogle"], GOOD["allowedTools"]))

    print("C. a file that grants anything else is refused")
    def variant(**changes):
        doc = json.loads(json.dumps(GOOD))
        doc.update(changes)
        return doc
    refused(tmp, "a built-in tool", variant(allowedTools=["mcp__loogle__lean_loogle", "Bash"]))
    refused(tmp, "a tool of a server not in the file", variant(allowedTools=["mcp__other__search"]))
    refused(tmp, "a wildcard", variant(allowedTools=["mcp__loogle__*"]))
    refused(tmp, "a whole server", variant(allowedTools=["mcp__loogle"]))
    refused(tmp, "no tool list", {"mcpServers": GOOD["mcpServers"]})
    refused(tmp, "an empty tool list", variant(allowedTools=[]))
    refused(tmp, "a duplicate tool", variant(allowedTools=["mcp__loogle__lean_loogle"] * 2))
    refused(tmp, "a relative command", variant(mcpServers={"loogle": {"command": "lean-lsp-mcp"}},
                                               allowedTools=["mcp__loogle__lean_loogle"]))
    refused(tmp, "a non-stdio server", variant(mcpServers={"loogle": {"type": "http", "url": "https://x"}},
                                               allowedTools=["mcp__loogle__lean_loogle"]))
    refused(tmp, "a server name with a double underscore",
            variant(mcpServers={"a__b": {"command": "/x"}}, allowedTools=["mcp__a__b__c"]))
    refused(tmp, "no servers", variant(mcpServers={}))
    refused(tmp, "not JSON", "{nope")
    refused(tmp, "a JSON list", "[]")
    try:
        reviewers.load_search_tools(os.path.join(tmp, "missing.json"))
    except ValueError:
        check("refused: a missing file", True)
    else:
        check("refused: a missing file", False)

    print("D. the trace records names and outcomes, never a query")
    def use(i, name, inp):
        return json.dumps({"type": "assistant", "message": {"content": [
            {"type": "tool_use", "id": f"t{i}", "name": name, "input": inp}]}})
    def result(i, is_error=False):
        return json.dumps({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": f"t{i}", "is_error": is_error, "content": SECRET}]}})
    lines = [json.dumps({"type": "system", "subtype": "init", "mcp_servers": [
                {"name": "loogle", "status": "connected"}, {"name": "leanexplore", "status": "failed"}]}),
             use(0, "mcp__loogle__lean_loogle", {"query": SECRET}), result(0),
             use(1, "mcp__leanexplore__search", {"query": SECRET, "limit": 5}), result(1, True),
             use(2, SECRET, {}), result(2, True)]
    lines += [x for i in range(3, 3 + 60) for x in (use(i, "Grep", {"pattern": SECRET, "path": "."}), result(i))]
    # Two configured tools that share their first 40 characters, and one MCP-shaped name the run
    # was not given.
    long_a, long_b = ("mcp__loogle__" + "x" * 40 + suffix for suffix in ("a", "b"))
    lines += [use(100, long_a, {}), result(100), use(101, long_b, {}), result(101),
              use(102, "mcp__loogle__not_configured", {}), result(102)]
    lines.insert(0, json.dumps({"type": "system", "subtype": "init", "mcp_servers": [
        {"name": "s" * 45 + "a", "status": "connected"}, {"name": "s" * 45 + "b", "status": "failed"}]}))
    given = {"tools": [*GOOD["allowedTools"], long_a, long_b]}
    trace, meta, _ = reviewers._tool_trace(lines, tmp, given)
    blob = json.dumps([trace, meta])
    check("search calls are in the trace by name",
          [e["tool"] for e in trace[:2]] == ["mcp__loogle__lean_loogle", "mcp__leanexplore__search"])
    check("with their outcome", [e.get("ok") for e in trace[:2]] == [True, False])
    check("no target for a search call", all("target" not in e for e in trace[:2]), trace[:2])
    check("counted past the trace cap", meta["calls_by_tool"].get("Grep") == 60 and meta["trace_truncated"],
          meta)
    check("search calls counted", meta["calls_by_tool"].get("mcp__loogle__lean_loogle") == 1
          and meta["calls_by_tool"].get("mcp__leanexplore__search") == 1, meta)
    check("only the tools the run was given are keys, by their whole names", set(meta["calls_by_tool"]) ==
          {"Grep", "mcp__loogle__lean_loogle", "mcp__leanexplore__search", long_a, long_b, "<other>"}, meta)
    check("an MCP-shaped name the run was not given is in the one bucket",
          meta["calls_by_tool"]["<other>"] == 2 and meta["calls_by_tool"][long_a] == 1, meta)
    _, bare, _ = reviewers._tool_trace(lines, tmp)
    check("with no search tools, no MCP name is a key",
          set(bare["calls_by_tool"]) == {"Grep", "<other>"}, bare)
    check("server start status recorded, by whole name",
          meta.get("mcp_servers") == {"leanexplore": "failed", "loogle": "connected",
                                      "s" * 45 + "a": "connected", "s" * 45 + "b": "failed"},
          meta.get("mcp_servers"))
    check("no query text in the count keys or the server statuses",
          SECRET not in json.dumps([meta.get("calls_by_tool"), meta.get("mcp_servers")]), blob)
    check("no query text among the search entries", SECRET not in json.dumps(trace[:2]))

    print("E. engine: only the named rubrics' reviewers get them")
    seen = {}
    def runner(prompt, cwd, model, env, search=None):
        rubric = re.search(r"ANGLE:(\S+)", prompt).group(1)
        marker = re.search(r"EPSILONERIDANI-VERDICT-\w+", prompt).group(0)
        seen[rubric] = (search, re.sub(r"EPSILONERIDANI-VERDICT-\w+", "MARK", prompt))
        vo = {"verdict": "approve", "summary": "ok", "findings": []}
        return {"returncode": 0, "text": f"analysis\n{marker}\n{json.dumps(vo)}", "cost_usd": 0.01,
                "usage": {"input_tokens": 1, "cached_input_tokens": 0, "output_tokens": 1}}
    code, err = engine(tmp, [], runner)
    plain = dict(seen); seen.clear()
    check("off: no reviewer gets tools", code is None and all(s is None for s, _ in plain.values()), (code, err[-300:]))
    check("off: the post plan is written, the store is not marked",
          engine.plan.is_file() and not (engine.store / "SEARCH_TOOLS_RUN").exists())
    plain_store = engine.store
    code, err = engine(tmp, ["--search-tools", good], runner)
    check("on: the run completes", code is None, (code, err[-300:]))
    check("on: no post plan is written", not engine.plan.exists())
    check("on: the store is marked", (engine.store / "SEARCH_TOOLS_RUN").is_file())
    marked = engine.store
    calls = dict(seen)
    code, err = engine(tmp, [], runner, store=marked)
    check("an ordinary run refuses a marked store, before any reviewer",
          code not in (None, 0) and "--search-tools" in str(code) + err and seen == calls, (code, err[-200:]))
    code, err = engine(tmp, ["--search-tools", good], runner, store=plain_store)
    check("a run with search tools refuses a store that holds review state",
          code not in (None, 0) and "EMPTY" in str(code) + err and seen == calls, (code, err[-200:]))
    check("and leaves it unmarked", not (plain_store / "SEARCH_TOOLS_RUN").exists())
    import post  # noqa: PLC0415 - only this check needs it
    (marked / "plan.json").write_text("{}")
    with patch.object(sys, "argv", ["post", "--repo", "Owner/Repo", "--pr", "1", "--plan",
                                    str(marked / "plan.json"), "--store", str(marked)]), \
            patch.dict(os.environ, {"GH_TOKEN": "x"}), contextlib.redirect_stderr(io.StringIO()) as post_err:
        try:
            post.main()
            posted = "no exit"
        except SystemExit as e:
            posted = e.code
    check("post.py refuses a marked store", posted == 1 and "--search-tools" in post_err.getvalue(),
          (posted, post_err.getvalue()))
    check("reuse gets the tools", seen["reuse"][0] is not None and seen["reuse"][0]["tools"] == GOOD["allowedTools"])
    check("the other rubrics do not", seen["correctness"][0] is None and seen["scope"][0] is None)
    check("the other rubrics' prompts are unchanged",
          seen["correctness"][1] == plain["correctness"][1] and seen["scope"][1] == plain["scope"][1])
    with_hint, without = seen["reuse"][1], plain["reuse"][1]
    check("reuse's prompt names the tools", "`mcp__loogle__lean_loogle`, `mcp__leanexplore__search`" in with_hint)
    check("and keeps grep as the evidence", "shows the grep" in with_hint)
    cut = without.index("review angle for reuse") + len("review angle for reuse")
    check("identical up to the end of the rubric's angle", with_hint[:cut] == without[:cut])
    seen.clear()
    code, err = engine(tmp, ["--search-tools", good, "--search-tools-rubrics", "scope,correctness"], runner)
    check("--search-tools-rubrics chooses the rubrics",
          [r for r, (s, _) in sorted(seen.items()) if s] == ["correctness", "scope"], sorted(seen))
    code, err = engine(tmp, ["--search-tools", good, "--auto-merge"], runner)
    check("--auto-merge refuses it", code not in (None, 0) and "--auto-merge" in str(code) + err, (code, err[-200:]))
    code, err = engine(tmp, ["--search-tools", write(tmp, "b.json", {"mcpServers": {}})], runner)
    check("a bad file stops the run before any reviewer", code not in (None, 0), code)

    print("F. CLI: a test arm that cannot reach a PR or the persistent store")
    cmd, msg = cli_run(tmp, ["--no-archive"])
    check("off: the engine never sees the flag", cmd is not None and "--search-tools" not in cmd, msg)
    cmd, msg = cli_run(tmp, ["--no-archive", "--search-tools", good])
    check("without --shadow or --fresh: refused", cmd is None and "--fresh" in (msg or ""), msg)
    cmd, msg = cli_run(tmp, ["--fresh", "--post", "--search-tools", good])
    check("with --post: refused", cmd is None and "--post" in (msg or ""), msg)
    cmd, msg = cli_run(tmp, ["--no-archive", "--fresh", "--store", os.path.join(tmp, "kept"), "--search-tools", good])
    check("with --fresh and a named --store: refused", cmd is None and "--store" in (msg or ""), msg)
    cmd, msg = cli_run(tmp, ["--no-archive", "--fresh", "--search-tools", good])
    check("with --fresh: reaches the engine",
          cmd is not None and cmd[cmd.index("--search-tools") + 1] == str(pathlib.Path(good).resolve()), msg)
    check("default rubrics are the engine's", cmd is not None and "--search-tools-rubrics" not in cmd)
    cmd, msg = cli_run(tmp, ["--no-archive", "--fresh"], env={"EPSILONERIDANI_REVIEW_SEARCH_MCP": good})
    check("the environment variable is the default", cmd is not None and "--search-tools" in cmd, msg)
    cmd, msg = cli_run(tmp, ["--no-archive", "--fresh", "--search-tools", good,
                             "--search-tools-rubrics", "reuse,generality"])
    check("--search-tools-rubrics is forwarded",
          cmd is not None and cmd[cmd.index("--search-tools-rubrics") + 1] == "reuse,generality", msg)
    cmd, msg = cli_run(tmp, ["--no-archive", "--fresh", "--search-tools", os.path.join(tmp, "nope.json")])
    check("a missing file is refused", cmd is None and "no such file" in (msg or ""), msg)
    cmd, msg = cli_run(tmp, ["--no-archive", "--fresh", "--search-tools-rubrics", "reuse"])
    check("--search-tools-rubrics alone is refused", cmd is None, msg)

    print(f"\n{'PASS' if not fails else 'FAIL'}: {fails} failure(s)")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
