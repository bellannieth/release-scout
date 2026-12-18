"""Logging relay for OpenAI-compatible providers (diagnostics only).

Point an OpenMinion connection's base_url at http://127.0.0.1:PORT and set
RELAY_UPSTREAM; every request/response pair is appended to RELAY_LOG as JSONL
(headers are not logged, so no credentials end up in the file).
"""
import json, os, sys, time, urllib.request, urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UP = os.environ["RELAY_UPSTREAM"].rstrip("/")
LOG = os.environ.get("RELAY_LOG", "relay.jsonl")


class H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        body = json.loads(raw or b"{}")
        stream = bool(body.pop("stream", False))
        body.pop("stream_options", None)
        req = urllib.request.Request(UP + self.path,
                                     data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Authorization": self.headers.get("Authorization", "")})
        t0 = time.time()
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                code, data = r.status, r.read()
        except urllib.error.HTTPError as e:
            code, data = e.code, e.read()
        dt = round(time.time() - t0, 2)
        try: resp = json.loads(data)
        except Exception: resp = data.decode(errors="replace")
        with open(LOG, "a") as fh:
            fh.write(json.dumps({"t": time.time(), "seconds": dt, "status": code, "request": body, "response": resp}) + "\n")
        if stream and code == 200 and isinstance(resp, dict):
            ch = resp["choices"][0]; msg = ch.get("message", {})
            delta = {"role": "assistant"}
            if msg.get("content"): delta["content"] = msg["content"]
            if msg.get("tool_calls"):
                delta["tool_calls"] = [dict(tc, index=i) for i, tc in enumerate(msg["tool_calls"])]
            base = {"id": resp.get("id"), "object": "chat.completion.chunk", "model": resp.get("model")}
            out = f"data: {json.dumps(dict(base, choices=[{'index':0,'delta':delta,'finish_reason':None}]))}\n\n"
            out += f"data: {json.dumps(dict(base, choices=[{'index':0,'delta':{},'finish_reason':ch.get('finish_reason')}]))}\n\n"
            out += f"data: {json.dumps(dict(base, choices=[], usage=resp.get('usage')))}\n\ndata: [DONE]\n\n"
            self.send_response(200); self.send_header("Content-Type", "text/event-stream"); self.end_headers()
            self.wfile.write(out.encode()); return
        self.send_response(code); self.send_header("Content-Type", "application/json"); self.end_headers()
        self.wfile.write(data)


if __name__ == "__main__":
    port = int(sys.argv[1]) if len(sys.argv) > 1 else 8790
    ThreadingHTTPServer(("127.0.0.1", port), H).serve_forever()
