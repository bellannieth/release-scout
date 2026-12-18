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
    assert {"repo_commits", "repo_diffstat", "publish_release_notes"} <= set(_tool_calls())


def test_denied_approval_does_not_write(om_home, sample_repo):
    report = run_release_brief(
        sample_repo, "v0.1.0", approval_callback=lambda *a: False, log=lambda *_: None
    )
    assert not report.published
    assert not (sample_repo / "RELEASE_NOTES.md").exists()


def test_clean_text_strips_envelope():
    assert clean_text("openminion: hello: world") == "hello: world"
