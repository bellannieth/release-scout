"""Release Scout: a release-notes agent built on the OpenMinion 0.1 Python SDK."""

from .workflow import ReleaseBrief, RunReport, ask_followup, run_release_brief

__all__ = ["ReleaseBrief", "RunReport", "ask_followup", "run_release_brief"]
__version__ = "0.1.0"
