import pytest

from release_scout import tools as t


def test_commits_and_diffstat(sample_repo):
    t.set_repo_root(sample_repo)
    log = t.repo_commits("v0.1.0")
    assert "feat: add greet() helper" in log and len(log.strip().splitlines()) == 3
    assert "greet.py" in t.repo_diffstat("v0.1.0")
    assert t.repo_tags().startswith("v0.1.0")


def test_rejects_option_injection_and_path_escape(sample_repo):
    t.set_repo_root(sample_repo)
    with pytest.raises(ValueError):
        t.repo_commits("--output=/tmp/x")
    assert t.repo_read_file("../../etc/passwd").startswith("refused")
    assert "greet" in t.repo_read_file("greet.py")
