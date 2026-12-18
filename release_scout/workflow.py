"""Release Scout workflow built on the OpenMinion 0.1 Python SDK.

Steps:

1. **scout**: an ``Agent`` with read-only git tools and a typed
   ``ReleaseBrief`` output. Its first call is forced to ``repo_commits`` so every
   brief is grounded in the actual commit range.
2. **review**: a bounded ``subagent`` of the scout that checks the brief
   against the raw commit list and flags unsupported claims.
3. **publish**: an ``Agent`` whose only tool is ``publish_release_notes``. That
   tool is a write, so OpenMinion's action policy asks the operator, through
   ``approval_callback``, before the file is written.

Each step's run_id, session_id, timing and stats are kept in a ``RunReport``
for diagnostics. The scout's session ID is stable per repository, so
``ask_followup`` can continue the same conversation in a later process.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Callable

from pydantic import BaseModel, Field

from openminion import Agent, subagent

from . import tools as t


class ReleaseBrief(BaseModel):
    version_suggestion: str = Field(description="Suggested next version, e.g. v0.1.28")
    headline: str = Field(description="One-sentence summary of the release")
    highlights: list[str] = Field(default_factory=list)
    fixes: list[str] = Field(default_factory=list)
    breaking_changes: list[str] = Field(default_factory=list)
    docs_and_internal: list[str] = Field(default_factory=list)
    risk_notes: list[str] = Field(default_factory=list)
    commit_count: int = 0


SCOUT_INSTRUCTIONS = """You are Release Scout, a release-notes assistant.
Use the git tools to inspect the commit range you are given. Call repo_commits first,
then repo_diffstat, and repo_show_commit only for commits whose subject is unclear.
Base every bullet on commits you actually saw; never invent features.
Group user-facing changes as highlights, bug fixes as fixes, documentation,
CI and refactors as docs_and_internal. List breaking_changes only if a commit
says so. Put anything a release manager should double-check in risk_notes.
Set commit_count to the number of commits repo_commits returned.
Return only a JSON object with these fields: version_suggestion, headline,
highlights, fixes, breaking_changes, docs_and_internal, risk_notes,
commit_count."""

REVIEW_INSTRUCTIONS = """You are a strict release reviewer. You receive a draft
release brief and the raw commit list it came from. Reply with at most five
short bullet points naming claims in the brief that the commits do not support,
or important commits the brief missed. If the brief is accurate, reply
exactly: LGTM."""

PUBLISH_INSTRUCTIONS = """You publish release notes. Call publish_release_notes
exactly once with the markdown you are given, unchanged, then confirm in one
sentence."""


ApprovalCallback = Callable[[str, dict[str, Any], str], bool]


@dataclass
class StepReport:
    step: str
    seconds: float
    run_id: str | None
    session_id: str | None
    run_state: str | None
    stats: dict[str, Any] = field(default_factory=dict)
    note: str = ""


@dataclass
class RunReport:
    repo: str
    since_ref: str
    until_ref: str
    steps: list[StepReport] = field(default_factory=list)
    brief: dict[str, Any] | None = None
    review: str = ""
    notes_path: str | None = None
    published: bool = False

    def to_json(self) -> str:
        return json.dumps(asdict(self), indent=2, default=str)


_ENVELOPE_RE = re.compile(r"^[A-Za-z0-9_.-]{1,64}: ")


def clean_text(text: str) -> str:
    """Strip the ``"<agent name>: "`` envelope OpenMinion 0.1 adds to replies."""

    return _ENVELOPE_RE.sub("", (text or "").strip(), count=1)


def session_id_for(repo: Path) -> str:
    return f"release-scout-{repo.name}"


def _step(name: str, started: float, result: Any, note: str = "") -> StepReport:
    return StepReport(
        step=name,
        seconds=round(time.perf_counter() - started, 2),
        run_id=getattr(result, "run_id", None),
        session_id=getattr(result, "session_id", None),
        run_state=getattr(result, "run_state", None),
        stats=dict(getattr(result, "stats", {}) or {}),
        note=note,
    )


def render_markdown(brief: ReleaseBrief, review: str, since_ref: str, until_ref: str) -> str:
    def section(title: str, items: list[str]) -> str:
        if not items:
            return ""
        return f"## {title}\n\n" + "\n".join(f"- {i}" for i in items) + "\n\n"

    body = f"# {brief.version_suggestion}\n\n_{brief.headline}_\n\n"
    body += f"Range: `{since_ref}..{until_ref}` ({brief.commit_count} commits)\n\n"
    body += section("Highlights", brief.highlights)
    body += section("Fixes", brief.fixes)
    body += section("Breaking changes", brief.breaking_changes)
    body += section("Docs, CI and internal", brief.docs_and_internal)
    body += section("Check before shipping", brief.risk_notes)
    if review and review.strip().upper() != "LGTM":
        body += "## Reviewer notes\n\n" + review.strip() + "\n"
    return body.rstrip() + "\n"


def run_release_brief(
    repo: str | Path,
    since_ref: str,
    until_ref: str = "HEAD",
    *,
    agent_id: str | None = None,
    approval_callback: ApprovalCallback | None = None,
    timeout_seconds: float = 240,
    log: Callable[[str], None] = print,
) -> RunReport:
    root = t.set_repo_root(repo)
    report = RunReport(repo=str(root), since_ref=since_ref, until_ref=until_ref)
    session_id = session_id_for(root)

    with Agent(
        name="release-scout",
        agent_id=agent_id,
        instructions=SCOUT_INSTRUCTIONS,
        tools=list(t.READ_TOOLS),
        forced_tools=["repo_commits"],
        output_type=ReleaseBrief,
        session_id=session_id,
    ) as scout:
        log(f"[1/3] scout: reading {since_ref}..{until_ref} in {root.name}")
        started = time.perf_counter()
        result = scout.run(
            f"Prepare a release brief for commits {since_ref}..{until_ref}.",
            timeout_seconds=timeout_seconds,
        )
        brief: ReleaseBrief = result.output
        report.brief = brief.model_dump()
        report.steps.append(_step("scout", started, result))
        log(f"      -> {brief.version_suggestion}: {brief.headline}")

        log("[2/3] review: subagent checks the brief against the commits")
        commits = t.repo_commits(since_ref, until_ref)
        reviewer = subagent(
            scout,
            name="release-reviewer",
            instructions=REVIEW_INSTRUCTIONS,
            timeout_seconds=int(timeout_seconds),
        )
        started = time.perf_counter()
        review = reviewer.run(
            "DRAFT BRIEF:\n"
            + brief.model_dump_json(indent=2)
            + "\n\nCOMMITS:\n"
            + commits
        )
        report.review = clean_text(review.text)
        report.steps.append(_step("review", started, review))
        log("      -> " + report.review.replace("\n", "\n         "))

    markdown = render_markdown(brief, report.review, since_ref, until_ref)

    log("[3/3] publish: write RELEASE_NOTES.md (policy asks for approval)")
    with Agent(
        name="release-publisher",
        agent_id=agent_id,
        instructions=PUBLISH_INSTRUCTIONS,
        tools=[t.publish_release_notes],
        forced_tools=["publish_release_notes"],
        session_id=f"{session_id}-publish",
    ) as publisher:
        started = time.perf_counter()
        published = publisher.run(
            "Write these release notes:\n\n" + markdown,
            approval_callback=approval_callback,
            timeout_seconds=timeout_seconds,
        )
        kind = str(published.metadata.get("respond_kind", ""))
        report.steps.append(_step("publish", started, published, note=kind))

    notes = root / t.NOTES_FILENAME
    report.published = notes.exists() and notes.read_text(encoding="utf-8").strip() != ""
    report.notes_path = str(notes) if report.published else None
    log(f"      -> {clean_text(published.text)[:200]}")
    return report


def ask_followup(
    repo: str | Path,
    question: str,
    *,
    agent_id: str | None = None,
    timeout_seconds: float = 180,
) -> str:
    """Continue the scout's session for this repository with a new question."""

    root = t.set_repo_root(repo)
    with Agent(
        name="release-scout",
        agent_id=agent_id,
        instructions=SCOUT_INSTRUCTIONS.split("Return only")[0],
        tools=list(t.READ_TOOLS),
        session_id=session_id_for(root),
    ) as scout:
        return clean_text(
            scout.run(question, resume=True, timeout_seconds=timeout_seconds).text
        )
