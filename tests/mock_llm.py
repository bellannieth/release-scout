"""Scripted OpenAI-compatible chat server for offline Release Scout tests.

It is not a model. It makes the tool calls a well-behaved model would make,
so tests exercise OpenMinion's real OpenAI adapter, tool loop, action policy
and structured-output validation without network access or a paid key.

Every request is appended to ``REQUESTS`` for assertions.
"""

from __future__ import annotations

import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

REQUESTS: list[dict[str, Any]] = []

BRIEF = {
    "version_suggestion": "v0.2.0",
    "headline": "Adds greeting tool and fixes date parsing.",
    "highlights": ["Add greet() helper"],
    "fixes": ["Fix date parsing for ISO weeks"],
    "breaking_changes": [],
    "docs_and_internal": ["Document setup steps"],
    "risk_notes": ["Date parsing fix lacks a regression test"],
    "commit_count": 3,
}


# OpenMinion's internal structured passes (memory capture, freshness routing,
# finalization and closure judgment) also arrive as forced submit_output calls.
RUNTIME_SCHEMAS: dict[str, dict[str, Any]] = {
    "UserMessageCandidateReport": {"items": []},
    "FreshnessContract": {
        "intent": "local repository task",
        "domain": "general",
        "time_sensitive": False,
        "needs_live_data": False,
        "needs_sources": False,
        "needs_exact_date": False,
        "answer_mode": "local_only",
        "reason": "answer comes from local tools",
        "confidence": 0.9,
    },
    "FinalizationStatus": {"status": "final_answer", "reasoning": "tools ran"},
    "ClosureJudgment": {"satisfied": True, "next_action": "close", "reason": "done"},
}


def _tool_names(body: dict[str, Any]) -> list[str]:
    return [t.get("function", {}).get("name", "") for t in body.get("tools") or []]


def _called(messages: list[dict[str, Any]]) -> list[str]:
    names: list[str] = []
    for m in messages:
        for call in m.get("tool_calls") or []:
            names.append(call.get("function", {}).get("name", ""))
    return names


def _last_user(messages: list[dict[str, Any]]) -> str:
    for m in reversed(messages):
        if m.get("role") == "user":
            c = m.get("content")
            if isinstance(c, list):
                return " ".join(p.get("text", "") for p in c if isinstance(p, dict))
            return str(c or "")
    return ""


def _range(text: str) -> tuple[str, str]:
    for word in text.replace(".", " . ").split():
        if ".." in word:
            a, b = word.split("..", 1)
            return a, b
    import re

    m = re.search(r"([\w./~^-]+)\.\.([\w./~^-]+)", text)
    return (m.group(1), m.group(2)) if m else ("HEAD~3", "HEAD")


def decide(body: dict[str, Any]) -> dict[str, Any]:
    """Return {'tool': (name, args)} or {'text': str}."""

    msgs = body.get("messages") or []
    tools = _tool_names(body)
    forced = ((body.get("tool_choice") or {}) if isinstance(body.get("tool_choice"), dict) else {})
    if forced.get("function", {}).get("name") == "submit_output" or tools == ["submit_output"]:
        schema = (body.get("tools") or [{}])[0].get("function", {}).get("parameters", {})
        title = schema.get("title", "")
        if title in RUNTIME_SCHEMAS:
            return {"tool": ("submit_output", dict(RUNTIME_SCHEMAS[title]))}
        return {"tool": ("submit_output", dict(BRIEF))}

    called = _called(msgs)
    user = _last_user(msgs)
    all_user = " ".join(
        str(m.get("content") or "") for m in msgs if m.get("role") == "user"
    )
    if "publish_release_notes" in tools:
        if "publish_release_notes" not in called:
            md = all_user.split("Write these release notes:", 1)[-1].strip()
            md = md.split('"objective_kind"')[0].rstrip('", ')
            return {"tool": ("publish_release_notes", {"markdown": md})}
        return {"text": "Release notes written to RELEASE_NOTES.md."}

    if "repo_commits" in tools:
        if "repo_commits" not in called:
            since, until = _range(all_user)
            return {"tool": ("repo_commits", {"since_ref": since, "until_ref": until})}
        if "repo_diffstat" not in called and "Prepare a release brief" in all_user:
            since, until = _range(all_user)
            return {"tool": ("repo_diffstat", {"since_ref": since, "until_ref": until})}
        if "Prepare a release brief" in all_user:
            return {"text": json.dumps(BRIEF)}
        return {"text": "Follow-up answer: the date parsing fix is the riskiest change."}

    if "DRAFT BRIEF" in all_user:
        return {"text": "- Risk note is reasonable; no unsupported claims found."}
    return {"text": "ok"}


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args: Any) -> None:  # quiet
        pass

    def do_GET(self) -> None:  # /models
        self._json({"object": "list", "data": [{"id": "mock-model", "object": "model"}]})

    def do_POST(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        REQUESTS.append(body)
        if os.environ.get("MOCK_LLM_LOG"):
            with open(os.environ["MOCK_LLM_LOG"], "a", encoding="utf-8") as fh:
                fh.write(json.dumps(body) + "\n")
        action = decide(body)
        if body.get("stream"):
            self._stream(action)
        else:
            self._json(self._completion(action))

    def _completion(self, action: dict[str, Any]) -> dict[str, Any]:
        if "tool" in action:
            name, args = action["tool"]
            msg = {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": f"call_{len(REQUESTS)}",
                        "type": "function",
                        "function": {"name": name, "arguments": json.dumps(args)},
                    }
                ],
            }
            finish = "tool_calls"
        else:
            msg = {"role": "assistant", "content": action["text"]}
            finish = "stop"
        return {
            "id": f"mock-{len(REQUESTS)}",
            "object": "chat.completion",
            "model": "mock-model",
            "choices": [{"index": 0, "message": msg, "finish_reason": finish}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20},
        }

    def _stream(self, action: dict[str, Any]) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        base = {"id": f"mock-{len(REQUESTS)}", "object": "chat.completion.chunk", "model": "mock-model"}

        def send(delta: dict[str, Any], finish: str | None = None) -> None:
            chunk = dict(base, choices=[{"index": 0, "delta": delta, "finish_reason": finish}])
            self.wfile.write(f"data: {json.dumps(chunk)}\n\n".encode())

        if "tool" in action:
            name, args = action["tool"]
            send({"role": "assistant", "tool_calls": [{"index": 0, "id": f"call_{len(REQUESTS)}", "type": "function", "function": {"name": name, "arguments": json.dumps(args)}}]})
            send({}, "tool_calls")
        else:
            send({"role": "assistant", "content": action["text"]})
            send({}, "stop")
        usage = dict(base, choices=[], usage={"prompt_tokens": 10, "completion_tokens": 10, "total_tokens": 20})
        self.wfile.write(f"data: {json.dumps(usage)}\n\ndata: [DONE]\n\n".encode())

    def _json(self, payload: dict[str, Any]) -> None:
        data = json.dumps(payload).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


def serve(port: int = 0) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


if __name__ == "__main__":
    import sys

    srv = serve(int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
    print(f"mock LLM on http://127.0.0.1:{srv.server_address[1]}/v1")
    threading.Event().wait()
