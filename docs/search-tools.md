# Declaration-search tools for reviewers (opt-in, for testing)

A reviewer finds existing declarations with `Grep` over the staged sources. `--search-tools`
adds search tools served by MCP servers that you install, so that the effect on the `reuse`
rubric can be measured. It is off unless you pass the flag, and it is not part of the audited
reviewer configuration: read [SECURITY.md](../SECURITY.md) (I2) first.

## The file

```json
{
  "mcpServers": {
    "loogle": {
      "command": "/opt/search/bin/lean-lsp-mcp",
      "args": ["--disable-tools", "lean_build,lean_code_actions,lean_completions,lean_declaration_file,lean_diagnostic_messages,lean_file_outline,lean_get_widget_source,lean_get_widgets,lean_goal,lean_hammer_premise,lean_hover_info,lean_leanfinder,lean_leansearch,lean_local_search,lean_minimal_hypotheses,lean_multi_attempt,lean_profile_proof,lean_references,lean_run_code,lean_term_goal,lean_verify"]
    },
    "leanexplore": {
      "command": "/opt/search/bin/lean-explore",
      "args": ["mcp", "serve", "--backend", "api"]
    }
  },
  "allowedTools": ["mcp__loogle__lean_loogle", "mcp__leanexplore__search"]
}
```

- `mcpServers`: stdio servers only. `command` must be an absolute path: the reviewer runs with
  a throwaway `HOME` and a minimal `PATH`. Give data locations as absolute paths in `args` or
  `env` for the same reason.
- A server starts with the reviewer's minimal environment (`PATH`, the throwaway `HOME`, the
  provider credential), not yours. Whatever else it needs, such as `HTTPS_PROXY` and
  `SSL_CERT_FILE` behind a proxy, or `HF_HUB_OFFLINE=1` for a local LeanExplore, goes in its
  `env`.
- `allowedTools`: required. Each entry is `mcp__<server>__<tool>` for a server in the file.
  The reviewer can see every tool a server offers, but only these are granted; a call to any
  other is denied. Disable what a server does not need to offer, as above.
- Anything else is refused before a reviewer starts.

The example queries two public services (Loogle and the LeanExplore API). That is the
quickest way to try it, and the least safe: queries leave the machine, and the services index
their own revisions of Mathlib and Physlib, not the PR's pins. Both servers have a local
mode: `--loogle-local` for lean-lsp-mcp, and `--backend local` with a downloaded or
self-built index for LeanExplore.

### Loogle at the PR base's pins, with no network

EpsilonEridani publishes a Loogle index of its pinned Mathlib with its Lake cache. In an
EpsilonEridani checkout that has Mathlib's oleans,

```bash
bash scripts/loogle-setup.sh . > loogle-mcp.json
```

builds Loogle, fetches the index and prints an `mcpServers` object with one server, `loogle`,
whose only tool is `loogle`. Add `"allowedTools": ["mcp__loogle__loogle"]` to make it a file
for `--search-tools`. The server makes no network requests and needs nothing in `env`: every
path, the toolchain's library included, is in its `args`. It reads the checkout it was set
up in, so it covers Mathlib at that checkout's pins, not a PR that moves them. See "Using
the index" in that repository's `docs/cache-infrastructure.md`.

## Running a comparison

Two shadow arms on the same head, both fresh, differing only in the tools:

```bash
epsiloneridani-review 139 --shadow --label reuse-base   --rubrics reuse --reviewer claude --expect-head <sha>
epsiloneridani-review 139 --shadow --label reuse-search --rubrics reuse --reviewer claude --expect-head <sha> \
    --search-tools /abs/path/search-tools.json
```

A shadow arm posts nothing on the PR and archives its records publicly. For a private try,
use `--fresh --no-archive --no-coordinate` without `--post` instead of `--shadow`.

Either way the run uses a scratch store: `--shadow` ignores `--store`, and `--fresh` with
`--search-tools` refuses it. The engine
marks the store it used and writes no post plan, so the verdicts can neither be posted nor
picked up by a later ordinary round.

- Only a Claude-CLI reviewer (`claude`, `sonnet`) gets the tools; with another reviewer drawn,
  the rubric runs as usual.
- `--search-tools-rubrics reuse,generality` chooses the rubrics (default: `reuse`).
- The reviewer is told that a hit is a lead: a finding still needs the grep hit in the
  workspace.

## What is recorded

In each run record (`epsiloneridani.run/v1`):

- `search_tools`: the server and tool names the reviewer was given. Absent on ordinary runs.
- `tool_trace`: each call by tool name and outcome. A search call has no `target`: the
  query is never recorded.
- `tool_trace_meta.calls_by_tool`: calls per tool for the whole run, past the trace's 40-call
  cap. Now present on every Claude run, so the baseline arm's `Grep` count is comparable.
- `tool_trace_meta.mcp_servers`: whether each server started (`connected`, `failed`), so
  "the server never came up" is not mistaken for "the reviewer chose not to search".

## Limits

- Not available to Codex, Kiro, pi or agy reviewers.
- Not wired into any workflow, and not supported inside a worker's Bubble review.
- Cost: the tools change the request, so the `reuse` reviewer may not share the prompt cache
  the lead rubric warmed. Compare cost per arm, not only verdicts.
