# Building Blocks Tested & What We Learned

Environment: openminion 0.1.27 (source checkout `77f0754b`), Python 3.13, Linux.
Evidence comes from the offline test suite (scripted OpenAI-compatible server,
every request logged) and from live model runs (see "Live run" below).

## Building Blocks Tested

| Block | Result | Notes |
| --- | --- | --- |
| `Agent` execution | Worked | Context-manager lifecycle is clean; `run_id`, `run_state` and `session_id` come back on every result. |
| `@tool` decorator + policy classification | Worked, with one bug | `READ_ONLY` + `idempotent` tools run without prompts. The undecorated-scope write tool correctly routes to confirmation. **Bug:** names that equal a built-in alias are hijacked (below). |
| `forced_tools` | Worked | The first act-loop request offers only the forced tool, which makes runs reproducible. |
| `approval_callback` | Worked | Called exactly once, only for the write tool. Returning `False` produces "Confirmation denied" and no side effect (covered by a test). |
| `output_type` (Pydantic) | Worked | The JSON brief was parsed from the final reply, including when it was wrapped in the envelope prefix (below). |
| `subagent` delegation | Worked | The child shares the parent runtime and returns a normal `AgentRunResult` with its own `run_id`. |
| Sessions / `resume=True` | Worked | A stable per-repo `session_id` lets `ask` continue the scout conversation in a new process. |
| Provider config (`openminion setup`) | Worked | `custom-openai-compatible` and `gemini` presets, `api_key_env` indirection. |
| Diagnostics | Partly | Per-step `stats` come back, but there's no SDK-level count of the LLM calls a turn made (see learning 2). |

## Bug found (reproducible)

**A custom `@tool` named like a built-in tool alias is unusable.** Defining
`@tool def git_log(...)` and running an Agent with it fails before the
function ever runs:

```
act_loop_adaptive does not expose tool 'git.log' in the current loop. Activate it before use.
```

The provider request offers `git_log`, and the model calls `git_log`, but
`ToolRegistryManager.normalize_raw_name` maps the call to the built-in
`git.log` alias before it checks registered custom tools.
Full report with steps, expected/actual, cause and suggested fix:
[docs/ISSUE_tool_alias_collision.md](docs/ISSUE_tool_alias_collision.md). Repro:
`tests/repro_tool_alias_collision.py`.
Workaround used here: prefix every tool name with `repo_`.

## What We Learned (actionable feedback)

1. **Warn on tool-name collisions at registration.** The bug above costs a
   newcomer real time, because the error message is about "activation", not
   naming. A check in `Agent(tools=...)` against `raw_to_model_tool_id` would
   catch it immediately.

2. **One `agent.run()` is many model calls. Show that to SDK users.** In the
   offline log, a single tool-using scout turn produced about 11 provider
   requests:
   memory capture (`UserMessageCandidateReport`), freshness routing
   (`FreshnessContract`, ×2), the act loop, `FinalizationStatus`,
   `ClosureJudgment` and closure answer repair. The whole three-step workflow
   made 24 requests. That matters for latency, rate limits on free tiers, and
   decentralized inference cost such as Cortensor Portal. Suggest:
   - `result.stats["llm_calls"]` broken down by purpose;
   - a documented "lean" profile (no memory capture or freshness pass) for
     bounded tool workflows like this one.

3. **`AgentRunResult.text` includes a channel envelope.** Every reply is
   prefixed with `"<default agent name>: "`
   (`services/brain/post_execution/postprocess_response.py:276`). It also
   uses the *config's* default agent name, not the SDK `Agent(name=...)`. SDK
   callers want the raw text; Release Scout strips it with `clean_text()`.
   Suggest exposing `result.text` raw and moving the envelope to
   console channels only.

4. **Missing config raises a raw `ConfigManagerError` from deep in
   `Agent.run()`.** A first-run message such as "No OpenMinion config found
   at ... run `openminion setup`" at `Agent.__enter__` would help.

5. **Internal structured passes need to be documented for mock/eval
   authors.** Writing a deterministic test double required reverse-engineering
   five internal `submit_output` schemas (`UserMessageCandidateReport`,
   `FreshnessContract`, `FinalizationStatus`, `ClosureJudgment`,
   `_ClosureFinalAnswerRepair`). A supported scripted/fake provider for
   tool-calling tests would make OpenMinion apps much easier to unit-test.
   `tests/mock_llm.py` here is a starting point and could be upstreamed.

6. **What worked well:** the policy model (READ_ONLY / write / dangerous)
   maps directly onto a human-in-the-loop workflow with zero custom policy
   code, and `subagent()` made the reviewer step a few lines.

## Live run

_Pending: filled in from the live model run (provider, model, latency per
step, call count, output quality)._
