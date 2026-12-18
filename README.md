# Release Scout

A release-notes agent built on the **OpenMinion 0.1 Python SDK**, submitted
to Cortensor Hackathon #5 (Mainnet Full Alpha builder round).

Give it a git repository and a base ref (usually the last tag). It:

1. **Scouts** the commit range with read-only git tools and returns a typed,
   Pydantic-validated `ReleaseBrief`.
2. **Reviews** the brief with a bounded subagent that checks it against the
   raw commit list and flags unsupported claims.
3. **Publishes** `RELEASE_NOTES.md` through a write tool. OpenMinion's action
   policy pauses before that write and asks a human operator for approval.
4. **Answers follow-ups** in the same per-repository session, e.g.
   `release-scout ask . "which change is riskiest?"`.

It is the repeatable "what changed since the last tag, and is it safe to ship?"
workflow that Cortensor and OpenMinion maintainers run before every release.

## Quick start

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -e ".[test]"          # installs openminion>=0.1.27,<0.2

# Configure any OpenMinion provider once. Examples:
export GEMINI_API_KEY=...         # or OPENAI_API_KEY / ANTHROPIC_API_KEY / CORTENSOR_API_KEY
openminion setup --provider gemini --model gemini-3.5-flash-lite --no-chat   # tested live
# Cortensor Portal:
# openminion setup --provider cortensor-portal --model oss-20b --no-chat
openminion doctor --check-turn    # one bounded live request

# Run it on any repository
release-scout brief /path/to/repo --since v0.1.26          # asks before writing
release-scout brief /path/to/repo --since v0.1.26 --approve yes --report runs/run.json
release-scout ask   /path/to/repo "Which change needs a regression test?"
```

`--approve ask|yes|no` controls the operator decision. `--report` writes a
JSON run report with each step's `run_id`, `session_id`, `run_state`, timing
and stats.

Tested live on `gemini-3.5-flash-lite` against OpenMinion's own
`v0.1.26..v0.1.27` release. See [FINDINGS.md](FINDINGS.md#live-run) and
[`runs/live/`](runs/live/). Free-tier keys hit rate limits quickly, because each
OpenMinion turn makes about 10 provider calls.

## Offline tests (no key needed)

```bash
pytest -q
```

`tests/mock_llm.py` is a scripted OpenAI-compatible server. It plays the model
role, including OpenMinion's internal structured passes, so the tests run the
**real** OpenMinion runtime: the OpenAI adapter, adaptive tool loop, action
policy and approval callback, subagent and structured-output validation. Each
test uses its own `OPENMINION_HOME`.

## How it uses the OpenMinion SDK

| Building block | Where | How |
| --- | --- | --- |
| Agent execution | `workflow.py` | `Agent(...)` context managers, `agent.run(..., timeout_seconds=)` |
| Models / providers | config | Provider-neutral code. Any `openminion setup` preset works (Gemini, OpenAI, Anthropic, Cortensor Portal/Router) |
| Tools | `tools.py` | `@tool(min_scope="READ_ONLY", idempotent=True)` for git reads; default write classification for `publish_release_notes` |
| Forced tool use | `workflow.py` | `forced_tools=["repo_commits"]` grounds every brief in a real `git log` |
| Permissions / approval | `cli.py` | `approval_callback(tool_name, args, approval_id)` gates the file write; deny is tested |
| Structured output | `workflow.py` | `output_type=ReleaseBrief` (Pydantic); `AgentOutputValidationError` handled in the CLI |
| Delegation | `workflow.py` | `subagent(scout, name="release-reviewer", ...)` shares the parent runtime with bounded timeout |
| Sessions | `workflow.py` | Stable `session_id` per repo; `ask` continues it with `run(..., resume=True)` |
| Diagnostics | `RunReport` | `run_id`, `run_state`, `stats` captured per step; `openminion doctor --check-turn` |
| Errors | `cli.py` | `ProviderError`, `TurnTimeoutError`, `AgentOutputValidationError` mapped to exit codes |

Reliability: large inputs (draft brief, notes) are staged by the app and read
through tools, so prompts stay short. Turns that fail for protocol reasons get
one retry on a fresh thread, and a failed review is flagged instead of published.

Safety: the repository root is fixed by the application, not the model. Refs
are validated (no `--option` injection), file reads cannot escape the repo,
and the only write goes through the approval gate.

## Findings

Two OpenMinion bugs are filed upstream:
[openminion/openminion#1294](https://github.com/openminion/openminion/issues/1294) (custom tool named like a
built-in alias, e.g. `git_log`, is unusable) and
[openminion/openminion#1295](https://github.com/openminion/openminion/issues/1295) (`task_update` schema says
`objective` is optional, but `start`/`replace` reject it without one).
See [FINDINGS.md](FINDINGS.md) for the Building Blocks Tested and What We
Learned notes. The OpenMinion bug report draft is in
[docs/ISSUE_tool_alias_collision.md](docs/ISSUE_tool_alias_collision.md) and
[docs/ISSUE_task_update_objective_schema.md](docs/ISSUE_task_update_objective_schema.md).

## Layout

```
release_scout/tools.py      read-only git tools + approval-gated writer
release_scout/workflow.py   scout -> review (subagent) -> publish pipeline
release_scout/cli.py        `release-scout brief|ask`
tests/mock_llm.py           scripted OpenAI-compatible model server
tests/repro_tool_alias_collision.py   minimal OpenMinion bug repro
tools/llm_relay.py          logging relay: what OpenMinion sends to the provider
tools/summarize_relay.py    calls / seconds / tokens per purpose
runs/live/                  logs, run report and notes from the live runs
```

## Dependencies

- [OpenMinion](https://github.com/openminion/openminion) (Apache-2.0)
- Pydantic (MIT)
- `git` on `PATH`

No secrets are stored in this repository. Provider keys come from your
environment through OpenMinion's `api_key_env` config.

License: Apache-2.0.
