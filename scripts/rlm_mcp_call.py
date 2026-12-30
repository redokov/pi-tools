#!/usr/bin/env python3
"""Call one tool of the local rlm-tools-bsl MCP server (streamable HTTP).

Usage: rlm_mcp_call.py <tool> <args.json> [url]
args.json is a UTF-8 file with the tool arguments (keeps Cyrillic paths off the command line).
"""
import json
import sys
import urllib.request

URL = sys.argv[3] if len(sys.argv) > 3 else "http://127.0.0.1:9000/mcp"


def post(payload, sid=None):
    req = urllib.request.Request(URL, data=json.dumps(payload).encode("utf-8"), method="POST")
    req.add_header("Content-Type", "application/json")
    req.add_header("Accept", "application/json, text/event-stream")
    if sid:
        req.add_header("Mcp-Session-Id", sid)
    with urllib.request.urlopen(req, timeout=120) as r:
        raw = r.read().decode("utf-8", "replace")
        return r.headers.get("Mcp-Session-Id"), raw


def body(raw):
    out = []
    for line in raw.splitlines():
        line = line.strip()
        if line.startswith("data:"):
            line = line[5:].strip()
        if line.startswith("{"):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    return out[-1] if out else {}


sid, _ = post({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "pi-setup", "version": "0"}}})
if sid:
    try:
        post({"jsonrpc": "2.0", "id": 0, "method": "notifications/initialized"}, sid)
    except Exception:
        pass
args = json.load(open(sys.argv[2], encoding="utf-8")) if len(sys.argv) > 2 and sys.argv[2] != "-" else {}
sid2, raw = post({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": sys.argv[1], "arguments": args}}, sid)
resp = body(raw)
if "error" in resp:
    print("ERROR", json.dumps(resp["error"], ensure_ascii=False)[:600])
    sys.exit(1)
res = resp.get("result", {})
texts = [c.get("text", "") for c in res.get("content", []) if c.get("type") == "text"]
print(("\n".join(texts) or json.dumps(res, ensure_ascii=False))[:3000])
if res.get("isError"):
    sys.exit(2)
