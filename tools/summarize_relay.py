"""Summarize a llm_relay.py JSONL log: calls, seconds and tokens per purpose."""
import collections, json, sys

calls, secs, statuses = collections.Counter(), collections.Counter(), collections.Counter()
tokens = collections.Counter()
for line in open(sys.argv[1], encoding="utf-8"):
    e = json.loads(line)
    tools = e["request"].get("tools") or []
    names = [t["function"]["name"] for t in tools]
    if names == ["submit_output"]:
        key = "internal:" + tools[0]["function"]["parameters"].get("title", "?")
    elif names:
        key = "act:" + "+".join(sorted(names))
    else:
        key = "plain"
    calls[key] += 1
    secs[key] += e["seconds"]
    statuses[e["status"]] += 1
    if isinstance(e["response"], dict):
        u = e["response"].get("usage") or {}
        tokens["prompt"] += u.get("prompt_tokens", 0)
        tokens["completion"] += u.get("completion_tokens", 0)
print(f"{'calls':>5} {'secs':>7}  purpose")
for k, v in calls.most_common():
    print(f"{v:>5} {secs[k]:>7.1f}  {k}")
print(f"total calls={sum(calls.values())} model_seconds={sum(secs.values()):.1f} "
      f"tokens={dict(tokens)} http={dict(statuses)}")
