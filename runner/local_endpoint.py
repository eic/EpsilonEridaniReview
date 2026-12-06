"""epsiloneridani-review local_endpoint — a self-hosted or free OpenAI-compatible model as a reviewer.

The `local` reviewer drives the model behind an OpenAI-compatible endpoint (for example glm-5 on
the NRP Nautilus managed LLM service) through the same `pi` agent the OpenRouter reviewers use.
It is explicit-only (never auto-drawn) and billed at $0: the endpoint costs us nothing per token,
and inventing an API price would distort the daily budget.

The endpoint is described by the same env file the worker's `--agent local` reads, named by
EPSILONERIDANI_LOCAL_ENDPOINT_FILE: shell-style `KEY=value` lines with OPENAI_BASE_URL (or
OPENAI_API_BASE), OPENAI_API_KEY and OPENAI_MODEL. The file is parsed, never sourced.
EPSILONERIDANI_LOCAL_MODEL overrides the model; EPSILONERIDANI_LOCAL_CONTEXT and
EPSILONERIDANI_LOCAL_MAX_TOKENS set the context window and output cap pi is told about.

Run as a script (runner/ on sys.path), so imports are flat siblings, not package-relative."""

import json, os, pathlib, re

ENV_FILE_VAR = "EPSILONERIDANI_LOCAL_ENDPOINT_FILE"
# pi resolves `apiKey` as an env-var NAME, so models.json never holds the secret itself.
API_KEY_ENV = "EPSILONERIDANI_LOCAL_API_KEY"
PI_PROVIDER = "local"
DEFAULT_CONTEXT = 131072
DEFAULT_MAX_TOKENS = 32000

_LINE_RE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)=(.*?)\s*$")


class EndpointError(RuntimeError):
    """The local endpoint is not configured or its file is unusable."""


def parse_env_file(text):
    """`KEY=value` pairs from a shell-style env file, without running it. Matching quotes around a
    value are removed; anything that is not a plain assignment is ignored."""
    out = {}
    for line in text.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = _LINE_RE.match(line)
        if not m:
            continue
        key, value = m.group(1), m.group(2)
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        out[key] = value
    return out


def configured(environ=None):
    """True when an endpoint file is named (whether or not it currently exists)."""
    return bool((( environ if environ is not None else os.environ).get(ENV_FILE_VAR) or "").strip())


def read_endpoint(environ=None):
    """{'base_url', 'api_key', 'model'} from the endpoint file. Raises EndpointError when it is not
    configured, unreadable, or lacks a base URL or model."""
    env = environ if environ is not None else os.environ
    raw = (env.get(ENV_FILE_VAR) or "").strip()
    if not raw:
        raise EndpointError(f"the local reviewer needs ${ENV_FILE_VAR} (an OpenAI-compatible endpoint file)")
    path = pathlib.Path(raw).expanduser()
    try:
        values = parse_env_file(path.read_text())
    except OSError as e:
        raise EndpointError(f"cannot read the local endpoint file {path}: {e}") from e
    base = (values.get("OPENAI_BASE_URL") or values.get("OPENAI_API_BASE") or "").strip().rstrip("/")
    if not base:
        raise EndpointError(f"{path} sets neither OPENAI_BASE_URL nor OPENAI_API_BASE")
    model = (env.get("EPSILONERIDANI_LOCAL_MODEL") or values.get("OPENAI_MODEL") or "").strip()
    if not model:
        raise EndpointError(f"{path} sets no OPENAI_MODEL (or set EPSILONERIDANI_LOCAL_MODEL)")
    return {"base_url": base, "api_key": (values.get("OPENAI_API_KEY") or "").strip(), "model": model}


def _int_env(env, name, default):
    try:
        return int((env.get(name) or "").strip() or default)
    except ValueError:
        return default


def pi_models_json(ep, environ=None):
    """pi's custom-provider config for this endpoint. vLLM and LiteLLM reject the `developer` role
    and `reasoning_effort`, hence the compat switches (as in the worker's `--agent local`)."""
    env = environ if environ is not None else os.environ
    window = _int_env(env, "EPSILONERIDANI_LOCAL_CONTEXT", DEFAULT_CONTEXT)
    max_out = _int_env(env, "EPSILONERIDANI_LOCAL_MAX_TOKENS", min(DEFAULT_MAX_TOKENS, window // 4))
    return {
        "providers": {
            PI_PROVIDER: {
                "baseUrl": ep["base_url"],
                "api": "openai-completions",
                "apiKey": API_KEY_ENV,
                "compat": {"supportsDeveloperRole": False, "supportsReasoningEffort": False},
                "models": [{
                    "id": ep["model"],
                    "name": f"{ep['model']} (local)",
                    "contextWindow": window,
                    "maxTokens": max_out,
                    "cost": {"input": 0, "output": 0, "cacheRead": 0, "cacheWrite": 0},
                }],
            }
        }
    }


def write_pi_agent_dir(ep, agent_dir, environ=None):
    """Write pi's private config dir (models.json only) and return it."""
    agent_dir = pathlib.Path(agent_dir)
    agent_dir.mkdir(parents=True, exist_ok=True)
    (agent_dir / "models.json").write_text(json.dumps(pi_models_json(ep, environ), indent=2) + "\n")
    return agent_dir
