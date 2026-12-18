"""End-to-end through OpenMinion's real runtime with a scripted model server."""

import mock_llm

from release_scout.workflow import clean_text, run_release_brief


def _tool_calls():
    names = []
    for body in mock_llm.REQUESTS:
        for m in body.get("messages") or []:
            for c in m.get("tool_calls") or []:
                names.append(c["function"]["name"])
    return names


def test_brief_review_publish_with_approval(om_home, sample_repo):
    seen = []

    def approve(tool_name, args, approval_id):
        seen.append(tool_name)
        return True

    report = run_release_brief(sample_repo, "v0.1.0", approval_callback=approve, log=lambda *_: None)

    assert report.brief["version_suggestion"] == "v0.2.0"
    assert [s.step for s in report.steps] == ["scout", "review", "publish"]
    assert all(s.run_state == "completed" for s in report.steps)
    assert seen == ["publish_release_notes"]  # only the write asked for approval
    assert report.published
    notes = (sample_repo / "RELEASE_NOTES.md").read_text()
    assert "Fix date parsing for ISO weeks" in notes and "openminion:" not in notes
    assert {"repo_commits", "repo_diffstat", "read_review_packet", "publish_release_notes"} <= set(_tool_calls())


def test_denied_approval_does_not_write(om_home, sample_repo):
    report = run_release_brief(
        sample_repo, "v0.1.0", approval_callback=lambda *a: False, log=lambda *_: None
    )
    assert not report.published
    assert not (sample_repo / "RELEASE_NOTES.md").exists()


def test_clean_text_strips_envelope():
    assert clean_text("openminion: hello: world") == "hello: world"
    assert clean_text("a: LGTM [TASK_UPDATE]{\"x\":1}[/TASK_UPDATE]") == "LGTM"
    assert clean_text("done.\n<confident_complete>\nstatus: complete") == "done."


class _FlakyAgent:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []

    def run(self, message, **kwargs):
        self.calls.append(kwargs)
        out = self.outcomes.pop(0)
        if isinstance(out, Exception):
            raise out
        return out


def test_retry_on_invalid_output_and_task_clarify():
    from types import SimpleNamespace

    from openminion import AgentOutputValidationError

    from release_scout.workflow import run_with_retry

    ok = SimpleNamespace(text="fine", metadata={})
    bad_json = AgentOutputValidationError("bad", raw_text="# markdown")
    agent = _FlakyAgent([bad_json, ok])
    assert run_with_retry(agent, "x") == (ok, 2)

    clarify = SimpleNamespace(
        text="openminion: I could not safely update the task conditions.", metadata={}
    )
    agent = _FlakyAgent([clarify, ok])
    result, attempts = run_with_retry(agent, "q", resume=True)
    assert (result, attempts) == (ok, 2)
    assert agent.calls[0] == {"resume": True} and agent.calls[1] == {}
