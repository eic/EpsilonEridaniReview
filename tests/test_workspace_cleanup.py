#!/usr/bin/env python3
"""A temp review workspace (~0.6 GiB: PR checkout + pinned upstream sources) is deleted on EVERY exit.

Before this, only a run that reached the end of main() deleted it; every die(), provider-down exit,
uncaught exception or SIGTERM'd round (worker timeout / drain) left one in $TMPDIR, and 77 of them
filled a worker host's root disk. Each case runs in a child process, so real atexit and signal
handling are exercised without touching this test process."""

import os, pathlib, signal, subprocess, sys, tempfile, textwrap, time

ROOT = pathlib.Path(__file__).resolve().parent.parent

PRELUDE = textwrap.dedent(f"""
    import pathlib, sys, tempfile, time
    sys.path.insert(0, {str(ROOT)!r})
    from runner import cli
""")

ARMED = PRELUDE + textwrap.dedent("""
    w = pathlib.Path(tempfile.mkdtemp(prefix="epsiloneridani-review-test-"))
    (w / "code").mkdir(); (w / "code" / "A.lean").write_text("x")
    cli._ACTIVE_WORKSPACES.append(w)
    cli._install_exit_cleanup()
    print(w, flush=True)
""")


def child(body, tmp, *, term_after=None):
    env = {**os.environ, "TMPDIR": str(tmp)}
    p = subprocess.Popen([sys.executable, "-c", body], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, env=env)
    if term_after is not None:
        line = p.stdout.readline()          # the workspace exists once its path is printed
        assert line.strip(), p.stderr.read()
        time.sleep(term_after)
        p.send_signal(signal.SIGTERM)
    out, err = p.communicate(timeout=60)
    return p.returncode, err


def leftovers(tmp):
    return sorted(x.name for x in pathlib.Path(tmp).glob("epsiloneridani-review-*"))


def case(name, body, want_rc, *, term_after=None, want_left=0):
    with tempfile.TemporaryDirectory() as tmp:
        rc, err = child(body, tmp, term_after=term_after)
        left = leftovers(tmp)
        assert rc == want_rc, f"{name}: exit {rc}, wanted {want_rc}\n{err[-800:]}"
        assert len(left) == want_left, f"{name}: workspaces left {left}, wanted {want_left}\n{err[-800:]}"
    print(f"ok  {name}")


def main():
    case("normal return", ARMED, 0)
    case("die()", ARMED + "cli.die('boom')\n", 1)
    case("provider-down exit", ARMED + "sys.exit(cli.PROVIDER_DOWN_EXIT)\n", cli_provider_down())
    case("uncaught exception", ARMED + "raise RuntimeError('boom')\n", 1)
    case("SIGTERM mid-run", ARMED + "time.sleep(30)\n", 143, term_after=0.3)
    # A signal that lands during the explicit cleanup itself: rmtree raises SystemExit part-way, so the
    # workspace must stay registered for the atexit pass to finish deleting it.
    case("SIGTERM during explicit cleanup", ARMED + textwrap.dedent("""
        real_rmtree, calls = cli.shutil.rmtree, []
        def interrupted_once(path, *a, **k):
            calls.append(path)
            if len(calls) == 1:
                (pathlib.Path(path) / "code" / "A.lean").unlink()   # partly deleted...
                raise SystemExit(143)                              # ...when the signal handler fires
            return real_rmtree(path, *a, **k)
        cli.shutil.rmtree = interrupted_once
        cli._delete_active_workspaces()
    """), 143)

    # Through main(): a run that dies right after creating its workspace (the PR head moved,
    # --expect-head mismatch) must not leave it behind; --keep and a caller's --workdir must survive.
    stubbed = PRELUDE + textwrap.dedent("""
        cli.need = lambda *a: None
        cli.shutil.which = lambda name, *a, **k: f"/usr/bin/{name}"
        cli.pr_ref_oids = lambda repo, pr: ("1111111111111111111111111111111111111111", "b" * 40)
        sys.argv = ["epsiloneridani-review", "7", "--reviewer", "claude", "--repo-dir", %r,
                    "--expect-head", "2222222222222222222222222222222222222222", "--no-upstream",
                    "--submitted-by", "test-reviewer"] + EXTRA   # else main() asks the real `gh` who we are
        cli.main()
    """) % str(ROOT)
    case("main(): die after workspace setup", stubbed.replace("EXTRA", "[]"), 1)
    case("main(): --keep keeps it", stubbed.replace("EXTRA", '["--keep"]'), 1, want_left=1)
    with tempfile.TemporaryDirectory() as tmp:
        wd = pathlib.Path(tmp) / "epsiloneridani-review-callers"
        rc, err = child(stubbed.replace("EXTRA", f'["--workdir", {str(wd)!r}]'), tmp)
        assert rc == 1 and wd.is_dir(), f"--workdir: rc {rc}, exists {wd.is_dir()}\n{err[-800:]}"
    print("ok  main(): a caller's --workdir is never deleted")
    print("\nall workspace-cleanup checks passed")


def cli_provider_down():
    sys.path.insert(0, str(ROOT))
    from runner import cli
    return cli.PROVIDER_DOWN_EXIT


if __name__ == "__main__":
    main()
