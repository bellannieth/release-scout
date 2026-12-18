import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
sys.path.insert(0, str(Path(__file__).parent.parent))

import mock_llm  # noqa: E402


@pytest.fixture(scope="session")
def mock_server():
    server = mock_llm.serve(0)
    yield f"http://127.0.0.1:{server.server_address[1]}/v1"
    server.shutdown()


@pytest.fixture()
def om_home(tmp_path, mock_server, monkeypatch):
    """Isolated OpenMinion home configured for the scripted mock model."""

    home = tmp_path / "om-home"
    monkeypatch.setenv("OPENMINION_HOME", str(home))
    monkeypatch.setenv("OPENAI_COMPATIBLE_API_KEY", "mock")
    exe = Path(sys.executable).parent / "openminion"
    subprocess.run(
        [str(exe), "setup", "--provider", "custom-openai-compatible",
         "--base-url", mock_server, "--model", "mock-model", "--no-chat"],
        check=True, capture_output=True, env=os.environ.copy(),
    )
    mock_llm.REQUESTS.clear()
    return home


@pytest.fixture()
def sample_repo(tmp_path):
    repo = tmp_path / "sample"
    repo.mkdir()

    def git(*args):
        subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)

    git("init", "-q")
    git("config", "user.email", "dev@example.invalid")
    git("config", "user.name", "Dev")
    for name, msg in [("a", "init"), ("greet.py", "feat: add greet() helper"),
                      ("dates.py", "fix: date parsing for ISO weeks"),
                      ("README.md", "docs: document setup steps")]:
        (repo / name).write_text(msg + "\n")
        git("add", ".")
        git("commit", "-qm", msg)
        if msg == "init":
            git("tag", "v0.1.0")
    return repo
