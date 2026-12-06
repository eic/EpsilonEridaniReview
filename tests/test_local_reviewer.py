#!/usr/bin/env python3
"""The `local` reviewer: a free OpenAI-compatible endpoint (e.g. glm-5 on NRP) driven through pi.

- the endpoint file is parsed (never sourced) into base URL, key and model;
- reviewer_env gives pi a private models.json that names the key by env var only, and passes
  ONLY that key (no OpenRouter/Anthropic/OpenAI key, no personal env);
- run_pi_local runs `pi --provider local`, read-only, and bills $0;
- the review CLI offers `local` only when it is named explicitly and configured."""

import json, os, pathlib, sys, tempfile, types

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "runner"))
import local_endpoint, reviewers  # noqa: E402

fails = []


def check(name, ok):
    print(("ok   " if ok else "FAIL ") + name)
    if not ok:
        fails.append(name)


ENDPOINT = '''# NRP endpoint (comments and odd lines are ignored)
OPENAI_BASE_URL="https://llm.example.org/v1/"
OPENAI_API_KEY='sk-local-test'
OPENAI_MODEL="glm-5"
echo not-an-assignment
'''


def test_read_endpoint(tmp):
    f = pathlib.Path(tmp) / "endpoint.env"
    f.write_text(ENDPOINT)
    env = {local_endpoint.ENV_FILE_VAR: str(f)}
    ep = local_endpoint.read_endpoint(env)
    check("base URL parsed, trailing slash dropped", ep["base_url"] == "https://llm.example.org/v1")
    check("quoted key parsed", ep["api_key"] == "sk-local-test")
    check("model parsed", ep["model"] == "glm-5")
    check("EPSILONERIDANI_LOCAL_MODEL overrides the model",
          local_endpoint.read_endpoint({**env, "EPSILONERIDANI_LOCAL_MODEL": "qwen"})["model"] == "qwen")
    for bad_env, why in (({}, "unset"), ({local_endpoint.ENV_FILE_VAR: str(f) + ".missing"}, "missing file")):
        try:
            local_endpoint.read_endpoint(bad_env)
            check(f"{why} endpoint is an error", False)
        except local_endpoint.EndpointError:
            check(f"{why} endpoint is an error", True)
    cfg = local_endpoint.pi_models_json(ep, {"EPSILONERIDANI_LOCAL_MAX_TOKENS": "64000"})
    prov = cfg["providers"]["local"]
    check("models.json names the key by env var, never the value",
          prov["apiKey"] == local_endpoint.API_KEY_ENV and "sk-local-test" not in json.dumps(cfg))
    check("models.json carries the output cap override", prov["models"][0]["maxTokens"] == 64000)
    check("models.json prices the model at 0", set(prov["models"][0]["cost"].values()) == {0})
    return f


def test_reviewer_env(f):
    old = os.environ.copy()
    try:
        os.environ.clear()
        os.environ.update(PATH="/usr/bin", LANG="C.UTF-8", HOME="/nonexistent",
                          OPENROUTER_API_KEY="must-not-leak", PERSONAL_SETTING="must-not-leak",
                          **{local_endpoint.ENV_FILE_VAR: str(f)})
        env, home = reviewers.reviewer_env("local", {"openrouter": "must-not-leak"}, subscription=True)
    finally:
        os.environ.clear()
        os.environ.update(old)
    try:
        check("only the local key is passed",
              set(env) == {"PATH", "HOME", "LANG", "CI", "PI_CODING_AGENT_DIR", local_endpoint.API_KEY_ENV})
        check("...with the endpoint's value", env[local_endpoint.API_KEY_ENV] == "sk-local-test")
        agent_dir = pathlib.Path(env["PI_CODING_AGENT_DIR"])
        check("pi's agent dir lives in the throwaway HOME", str(agent_dir).startswith(home))
        cfg = json.loads((agent_dir / "models.json").read_text())
        check("pi is pointed at the endpoint", cfg["providers"]["local"]["baseUrl"] == "https://llm.example.org/v1")
    finally:
        reviewers.cleanup_rev_home(home)


def test_run_pi_local():
    calls = []
    stdout = "\n".join(json.dumps(e) for e in [
        {"type": "message_end", "message": {"role": "assistant",
         "content": [{"type": "text", "text": "VERDICT: approve"}],
         "usage": {"input": 1000, "output": 200, "cacheRead": 50, "cost": {"total": 1.23}}}}])

    def fake_sh(cmd, **kw):
        calls.append((cmd, kw))
        return types.SimpleNamespace(returncode=0, stdout=stdout, stderr="")

    orig = reviewers.sh
    reviewers.sh = fake_sh
    try:
        out = reviewers.run_pi_local("PROMPT", "/tmp", "glm-5", {})
    finally:
        reviewers.sh = orig
    cmd, kw = calls[0]
    check("pi runs the local provider", cmd[cmd.index("--provider") + 1] == "local")
    check("...with the endpoint's model", cmd[cmd.index("--model") + 1] == "glm-5")
    check("...read-only tools only", cmd[cmd.index("--tools") + 1] == reviewers.PI_TOOLS)
    check("the prompt travels over stdin", kw.get("stdin_text") == "PROMPT" and "PROMPT" not in cmd)
    check("a local review costs $0, not an estimate", out["cost_usd"] == 0.0 and out["cost_estimated"] is False)
    check("token counts are still recorded", out["usage"]["output_tokens"] == 200)
    check("the verdict text comes through", out["text"] == "VERDICT: approve")


def main():
    with tempfile.TemporaryDirectory() as tmp:
        f = test_read_endpoint(tmp)
        test_reviewer_env(f)
    test_run_pi_local()
    print("FAIL" if fails else "PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
