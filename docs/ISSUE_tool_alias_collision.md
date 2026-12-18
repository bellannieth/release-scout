# Bug: a custom `@tool` named like a built-in tool alias (e.g. `git_log`) is unusable

**Affected:** openminion 0.1.27 (source checkout at `77f0754b`), Python 3.13, Linux.
Provider-independent (reproduced with a scripted OpenAI-compatible server).

## Steps to reproduce

```python
from openminion import Agent, tool

@tool(min_scope="READ_ONLY", idempotent=True)
def git_log(since_ref: str, until_ref: str = "HEAD") -> str:
    """Return commits in a range."""
    return "abc123 | dev | feat: something"

with Agent(tools=[git_log], forced_tools=["git_log"]) as agent:
    print(agent.run("Show commits v0.1.0..HEAD").text)
```

Full script: [`tests/repro_tool_alias_collision.py`](../tests/repro_tool_alias_collision.py)
(it runs the same tool as `git_log` and as `repo_commits`).

## Expected

The model is offered `git_log`, calls it, and the decorated function runs.

## Actual

The model is offered `git_log` (`tools: ["git_log"]` in the provider request) and
returns a `git_log` tool call, but the turn ends with:

```
openminion: act_loop_adaptive does not expose tool 'git.log' in the current loop. Activate it before use.
```

The same function registered as `repo_commits` works.

## Cause (from reading the source)

`ToolRegistryManager.normalize_raw_name` (`modules/tool/runtime/manager.py:319`)
resolves the raw alias table (`raw_to_model_tool_id`, where `git_log` is the
provider-safe alias of the built-in `git.log`) before it checks whether a custom
tool with that exact name is registered. The call is renamed to `git.log`, which
is not in the agent's allowed tool set, and `_validate_tool_calls`
(`modules/brain/loop/tools/postprocess/engine.py:703`) rejects it.

## Impact

Natural names such as `git_log` (and any other built-in's underscore alias) fail
silently at run time. Nothing warns at decoration or `Agent(...)` time, and
the message points to tool activation, not to a name collision.

## Suggested fix

Prefer an exact match against the agent's registered/allowed tools before
alias normalization, or reject the collision when `@tool`/`Agent(tools=...)`
registers the name, with a clear error.
