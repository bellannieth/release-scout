# Bug: `task_update` schema says `objective` is optional, but `start`/`replace` reject it without one

**Affected:** openminion 0.1.27 (`77f0754b`), Python 3.13, Linux, provider
`gemini` preset with `gemini-3.5-flash-lite` (OpenAI-compatible endpoint).

## Steps to reproduce

1. Run any SDK `Agent`/`subagent` turn whose first act-loop call is a user
   tool. For example, Release Scout's reviewer: `subagent(..., tools=[read_review_packet])`
   with the message `Review the staged draft brief for v0.1.26..v0.1.27.`
2. Log provider traffic (`tools/llm_relay.py`).

## Expected

The model follows the advertised `TaskContextUpdate` schema and the turn proceeds.

## Actual

The model sends a schema-valid hidden argument on the first tool call:

```json
{"task_update": {"operation": "start", "expected_revision": 0,
  "user_quote": "Review the staged draft brief for v0.1.26..v0.1.27."}}
```

`updated_task_context` (`modules/brain/loop/context/task_context.py`) raises
`ValueError("A new task requires an objective")`, and `task_entry.py:173` ends the turn with
"I could not safely update the task conditions. Please restate the current task and its
required conditions." This happened in 2/2 attempts in our final live run.

## Cause

`TaskContextUpdate.objective` is `str | None = None`
(`modules/brain/schemas/task_context.py:23`), so the JSON schema the model sees
marks it optional. The validator then requires it for `start` and `replace`.

## Suggested fix

Either express the rule in the schema (a discriminated union on `operation` with
`objective` required for `start`/`replace`), or default `objective` to
`user_quote` for `start` when it is missing, as the verbatim seed path already does.

## Related observation

The same entry protocol requires `user_quote` to be an exact substring of the
user input (`task_context.py:102`). Small models truncate long inputs (we saw it
with a ~4 KB message) or quote the *previous* turn on `resume=True`, which fails the
same way. Apps can work around it by keeping messages short. Release Scout stages
large inputs behind read tools for this reason.
