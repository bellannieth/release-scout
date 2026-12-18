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
| Diagnostics | Partly | Per-step `stats` come back, but there's no SDK-level count of the LLM calls a turn made (see learning 2). We built `tools/llm_relay.py` to get one. |
| Live provider: Gemini (`gemini` preset) | Worked after fixes | `gemini-3.5-flash-lite`: full workflow plus follow-up. The preset's recommended `gemini-2.5-flash` returns 404 for new keys. |
| Live provider: Gemma 4 (`gemma-4-26b-a4b-it`, `gemma-4-31b-it`) | Blocked by capacity | 31B returned 503 all day. 26B answered a probe but failed a run with 5×503 then 5×429. |

## Bugs found (reproducible)

Both bugs below are filed upstream:
[openminion/openminion#1294](https://github.com/openminion/openminion/issues/1294) and
[openminion/openminion#1295](https://github.com/openminion/openminion/issues/1295).

### 1. A custom `@tool` named like a built-in tool alias is unusable

Defining `@tool def git_log(...)` and running an Agent with it fails before the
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

### 2. The `task_update` schema and validator disagree about `objective`

OpenMinion adds a hidden `task_update` argument to user tools. Its JSON schema
marks `objective` optional, but the validator rejects `operation: "start"`
without one. In the final live run the reviewer subagent sent a schema-valid
`{"operation":"start","expected_revision":0,"user_quote":"<exact message>"}`
twice, and both turns ended with "I could not safely update the task
conditions." Full report: [docs/ISSUE_task_update_objective_schema.md](docs/ISSUE_task_update_objective_schema.md).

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

6. **The task-entry protocol is the main source of live failures on small
   models.** Every first tool call carries a hidden `task_update` whose
   `user_quote` must be an exact substring of the user message. We saw:
   truncated quotes on a ~4 KB message (publish failed), the *previous* turn
   quoted on `resume=True` (follow-up failed), the protocol leaked into answer
   text (`[TASK_UPDATE]`, `<finalization_status>`, `<confident_complete>`
   blocks), and bug 2. App-side mitigations in Release Scout: short messages
   with large inputs staged behind read tools, one retry on a fresh thread,
   stripping protocol blocks, and never publishing a failed review. Suggest:
   an `Agent(task_tracking=False)` option for bounded SDK turns, and lenient
   quote matching (whitespace- and length-normalized).

7. **429 on an internal pass ends the turn with a misleading message.**
   On `gemini-3-flash-preview` (free tier) a 429 on the `ClosureJudgment` pass
   produced "closure judgment unavailable; turn marked unverified", not a
   rate-limit error. 503s were retried, but that 429 was not. With about 10
   calls per turn, free-tier RPM limits are hit quickly. Suggest
   backoff-and-retry for 429 on internal passes and surfacing `RATE_LIMITED`.
   One memory-capture call took **194 s**; a timeout or async capture
   would stop it from blocking the turn.

8. **Provider errors drop the provider's message.** OpenMinion reported only
   `HTTP 404`, while Gemini's body explained "gemini-2.5-flash is no longer
   available to new users; use gemini-3.5-flash-lite". Include the provider's
   `error.message` in `ProviderError`. Also update the `gemini` preset's
   recommended model.

9. **`output_type` does not request JSON mode.** No `response_format` was
   sent, so one live run returned (good) markdown instead of JSON and failed
   validation. Passing `response_format: json_schema` where the profile
   declares `supports_json` would remove that failure class. A retry fixed it
   in our runs.

10. **Countable facts need code, not the model.** One live brief claimed 27
    commits for an 18-commit range. Release Scout now overwrites
    `commit_count` from git.

11. **What worked well:** the policy model (READ_ONLY / write / dangerous)
   maps directly onto a human-in-the-loop workflow with zero custom policy
   code, and `subagent()` made the reviewer step a few lines.

## Live run

Target: the OpenMinion repository itself, range `v0.1.26..v0.1.27` (the
actual 0.1.27 release, 18 non-merge commits). Provider: OpenMinion `gemini`
preset with `gemini-3.5-flash-lite`. Evidence is in [`runs/live/`](runs/live/).

| Run | Model | Result |
| --- | --- | --- |
| 1 | `gemini-2.5-flash` (preset default) | HTTP 404: model retired for new keys (finding 8) |
| 2 | flash-lite, before fixes | Scout OK. Reviewer leaked `[TASK_UPDATE]`; publish asked to "restate the task" (finding 6) |
| 3 | flash-lite, short prompts | **All 3 steps completed**; review LGTM; approval fired; notes written. `commit_count` wrong (27, finding 10) |
| 4 | flash-lite, retry added | Scout returned markdown, not JSON (finding 9); retry succeeded. Reviewer failed (bug 2) |
| 5 | `gemini-3-flash-preview` | 429 on closure judge, turn stopped (finding 7) |
| 6 | flash-lite, final code | **Scout first try, correct brief (18 commits); publish approved and written.** Reviewer failed 2/2 (bug 2), notes flagged for manual review. **Follow-up `ask` continued the session** and gave a grounded answer (`d0036015`) after inspecting the commit with a tool |
| 7 | `gemma-4-26b-a4b-it` | 5×503 then 5×429 within 10 s; no completed turn |

Run 6 timing and cost: scout 20.5 s, review 57.8 s, publish 15.2 s (1 min 36 s
wall). 23 provider calls, about 43.7k prompt tokens and 2.0k completion tokens.
Only 10 of the 23 calls were the agent's own act-loop work; the other 13 were
internal passes (memory capture ×7, freshness ×4, closure ×2). See
`runs/live/call-breakdown.txt`.

Output: [`runs/live/RELEASE_NOTES.openminion-v0.1.27.md`](runs/live/RELEASE_NOTES.openminion-v0.1.27.md)
