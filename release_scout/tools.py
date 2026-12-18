"""OpenMinion tools for Release Scout.

Every git tool is declared ``READ_ONLY`` + ``idempotent`` so OpenMinion's
default action policy runs it without a prompt. The one write tool,
``publish_release_notes``, keeps the default ``WRITE_SAFE`` classification with
unknown reversibility, so the policy routes it to the turn's
``approval_callback`` before it runs.

The repository root is fixed by the application (``set_repo_root``), never by
the model: tools take refs and relative paths only, and every path is checked
to stay inside the root.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path

from openminion import tool

_ROOT: Path | None = None
# Large inputs are staged by the application and read through tools, so user
# messages stay short (OpenMinion's task entry must quote them verbatim).
_STAGED: dict[str, str] = {"review_packet": "", "notes": ""}
_REF_RE = re.compile(r"^[A-Za-z0-9._/~^@{}-]{1,120}$")
MAX_OUTPUT_CHARS = 12_000
NOTES_FILENAME = "RELEASE_NOTES.md"


def set_repo_root(path: str | Path) -> Path:
    """Pin the repository every tool operates on."""

    global _ROOT
    root = Path(path).expanduser().resolve()
    if not (root / ".git").exists():
        raise ValueError(f"not a git repository: {root}")
    _ROOT = root
    return root


def repo_root() -> Path:
    if _ROOT is None:
        raise RuntimeError("repository root not set; call set_repo_root first")
    return _ROOT


def _check_ref(ref: str) -> str:
    ref = (ref or "").strip()
    if not ref or not _REF_RE.match(ref) or ref.startswith("-"):
        raise ValueError(f"invalid git ref: {ref!r}")
    return ref


def _git(*args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo_root()), *args],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    if proc.returncode != 0:
        return f"git error: {proc.stderr.strip()[:500]}"
    out = proc.stdout
    if len(out) > MAX_OUTPUT_CHARS:
        out = out[:MAX_OUTPUT_CHARS] + f"\n... [truncated at {MAX_OUTPUT_CHARS} chars]"
    return out


@tool(min_scope="READ_ONLY", idempotent=True)
def repo_tags(limit: int = 15) -> str:
    """List the most recent git tags (newest first) with their dates."""

    limit = max(1, min(int(limit), 50))
    out = _git(
        "tag",
        "--sort=-creatordate",
        "--format=%(refname:short) %(creatordate:short)",
    )
    lines = [ln for ln in out.splitlines() if ln.strip()][:limit]
    return "\n".join(lines) or "no tags"


@tool(min_scope="READ_ONLY", idempotent=True)
def repo_commits(since_ref: str, until_ref: str = "HEAD", max_commits: int = 80) -> str:
    """List commits in since_ref..until_ref as 'hash | author | subject' lines."""

    since_ref, until_ref = _check_ref(since_ref), _check_ref(until_ref)
    max_commits = max(1, min(int(max_commits), 300))
    return _git(
        "log",
        "--no-merges",
        f"--max-count={max_commits}",
        "--format=%h | %an | %s",
        f"{since_ref}..{until_ref}",
    ) or "no commits in range"


@tool(min_scope="READ_ONLY", idempotent=True)
def repo_diffstat(since_ref: str, until_ref: str = "HEAD") -> str:
    """Summarize files changed in since_ref..until_ref (git diff --stat)."""

    since_ref, until_ref = _check_ref(since_ref), _check_ref(until_ref)
    return _git("diff", "--stat=120", "--stat-count=60", f"{since_ref}..{until_ref}")


@tool(min_scope="READ_ONLY", idempotent=True)
def repo_show_commit(commit: str) -> str:
    """Show one commit's full message and per-file change summary."""

    commit = _check_ref(commit)
    return _git("show", "--stat", "--format=%H%n%an <redacted>%n%ad%n%n%B", commit)


@tool(min_scope="READ_ONLY", idempotent=True)
def repo_read_file(path: str, max_chars: int = 6000) -> str:
    """Read a text file inside the repository, such as CHANGELOG.md."""

    root = repo_root()
    target = (root / path).resolve()
    if root != target and root not in target.parents:
        return "refused: path escapes the repository"
    if not target.is_file():
        return f"not found: {path}"
    max_chars = max(200, min(int(max_chars), 20_000))
    return target.read_text(encoding="utf-8", errors="replace")[:max_chars]


def stage(key: str, text: str) -> None:
    _STAGED[key] = text


def staged(key: str) -> str:
    return _STAGED.get(key, "")


@tool(min_scope="READ_ONLY", idempotent=True)
def read_review_packet() -> str:
    """Return the draft release brief and the raw commit list to review."""

    return staged("review_packet") or "no review packet staged"


@tool(name="publish_release_notes")
def publish_release_notes() -> str:
    """Write the staged, operator-reviewed release notes to RELEASE_NOTES.md."""

    markdown = staged("notes")
    if not markdown.strip():
        return "nothing staged to publish"
    target = repo_root() / NOTES_FILENAME
    target.write_text(markdown.rstrip() + "\n", encoding="utf-8")
    return f"wrote {len(markdown)} chars to {target.name}"


READ_TOOLS = [repo_tags, repo_commits, repo_diffstat, repo_show_commit, repo_read_file]
