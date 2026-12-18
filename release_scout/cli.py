"""Command line entry point: ``python -m release_scout``."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from openminion import AgentOutputValidationError, ProviderError, TurnTimeoutError

from .workflow import ask_followup, run_release_brief


def make_approval(mode: str):
    """Operator decision for write tools: ask on the terminal, or fixed yes/no."""

    def decide(tool_name: str, args: dict[str, Any], approval_id: str) -> bool:
        preview = str(args.get("markdown", ""))[:600]
        print(f"\n--- approval requested: {tool_name} ({approval_id}) ---")
        print(preview + ("\n..." if len(str(args.get("markdown", ""))) > 600 else ""))
        print("---")
        if mode == "yes":
            print("operator: approved (--approve yes)")
            return True
        if mode == "no":
            print("operator: denied (--approve no)")
            return False
        answer = input("Write RELEASE_NOTES.md? [y/N] ").strip().lower()
        return answer in {"y", "yes"}

    return decide


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="release-scout", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    brief = sub.add_parser("brief", help="Draft, review and publish release notes")
    brief.add_argument("repo", type=Path)
    brief.add_argument("--since", required=True, help="Base ref, e.g. the last tag")
    brief.add_argument("--until", default="HEAD")
    brief.add_argument("--agent", default=None, help="Configured OpenMinion agent id")
    brief.add_argument("--approve", choices=("ask", "yes", "no"), default="ask")
    brief.add_argument("--timeout", type=float, default=240)
    brief.add_argument("--report", type=Path, help="Write the JSON run report here")

    ask = sub.add_parser("ask", help="Follow-up question in the repo's session")
    ask.add_argument("repo", type=Path)
    ask.add_argument("question")
    ask.add_argument("--agent", default=None)

    args = parser.parse_args(argv)
    try:
        if args.command == "ask":
            print(ask_followup(args.repo, args.question, agent_id=args.agent))
            return 0
        report = run_release_brief(
            args.repo,
            args.since,
            args.until,
            agent_id=args.agent,
            approval_callback=make_approval(args.approve),
            timeout_seconds=args.timeout,
        )
    except AgentOutputValidationError as exc:
        print(f"model returned an invalid brief:\n{exc.raw_text}", file=sys.stderr)
        return 2
    except (ProviderError, TurnTimeoutError) as exc:
        print(f"model call failed: {exc}", file=sys.stderr)
        return 1

    print("\nRun report:")
    for step in report.steps:
        print(f"  {step.step:<8} {step.seconds:>6.2f}s run={step.run_id} state={step.run_state} {step.note}")
    print(f"  published: {report.published} {report.notes_path or ''}")
    if args.report:
        args.report.write_text(report.to_json(), encoding="utf-8")
        print(f"  report: {args.report}")
    return 0 if report.published or args.approve == "no" else 3
