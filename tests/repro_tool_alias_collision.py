"""Minimal repro: a user @tool named like a built-in alias (git_log) is unusable.

Run with an OpenMinion config pointing at tests/mock_llm.py (see README).
"""
import sys

from openminion import Agent, tool


@tool(min_scope="READ_ONLY", idempotent=True)
def git_log(since_ref: str, until_ref: str = "HEAD") -> str:
    """Return commits in a range."""
    return f"abc123 | dev | feat: something ({since_ref}..{until_ref})"


@tool(min_scope="READ_ONLY", idempotent=True)
def repo_commits(since_ref: str, until_ref: str = "HEAD") -> str:
    """Return commits in a range."""
    return f"abc123 | dev | feat: something ({since_ref}..{until_ref})"


for fn in (git_log, repo_commits):
    name = fn.tool_decl.name
    with Agent(tools=[fn], forced_tools=[name], session_id=f"repro-{name}") as agent:
        result = agent.run("Show commits v0.1.0..HEAD")
    print(f"{name:13} -> {result.text[:160]!r}")
