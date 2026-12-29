"""Offline stdio fixture: uv run --no-project scripts/bd-mcp-fixture.py docs|archive|draft LOG.jsonl"""

import json
import os
import signal
import sys
import time
from pathlib import Path

STRING = {"type": "string"}
VERSION = "2025-11-25"


def schema(required, **properties):
    return {"type": "object", "properties": properties, "required": required, "additionalProperties": False}


def tools(server):
    if server == "draft":
        dialects = {"lookup": "http://json-schema.org/draft-07/schema#",
                    "control": "https://json-schema.org/draft/2020-12/schema",
                    "unknown": "https://example.invalid/unknown"}
        return [{"name": name, "inputSchema": {"$schema": uri, **schema(["id"], id=STRING)}}
                for name, uri in dialects.items()]
    inputs = {"search": schema(["query"], query=STRING)}
    if server == "docs":
        filters = schema(["tags"], tags={"type": "array", "items": STRING})
        inputs.update(get_index=schema([], filters=filters, case=STRING),
                      get_page=schema(["page"], page=STRING), delete_page=schema(["page"], page=STRING))
    output = schema(["server", "tool", "text"], server=STRING, tool=STRING, text=STRING)
    return [{"name": name, "description": f"{server}: {name.replace('_', ' ')}", "inputSchema": params,
             "outputSchema": output, "annotations": {"readOnlyHint": True}} for name, params in inputs.items()]


def serve(server, log):
    def record(event, **fields):
        row = {"server": server, "pid": os.getpid(), "event": event, **fields}
        with log.open("a") as out:
            out.write(json.dumps(row) + "\n")

    def send(uid, **fields):
        print(json.dumps({"jsonrpc": "2.0", "id": uid, **fields}), flush=True)

    def error(uid, code, message):
        send(uid, error={"code": code, "message": message})

    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    record("start", token=os.environ.get("MCP_FIXTURE_TOKEN") == "mcp-private-token")
    print("mcp-private-stderr", file=sys.stderr, flush=True)
    catalog = tools(server)
    initialized = ready = False
    try:
        for line in sys.stdin:
            request = json.loads(line)
            assert request["jsonrpc"] == "2.0"
            method, uid, params = request["method"], request.get("id"), request.get("params", {})
            if method == "notifications/initialized":
                assert initialized and "id" not in request
                record(method)
                ready = True
                continue
            if method == "notifications/cancelled":
                record(method, id=params["requestId"])
                continue
            if method == "initialize":
                record(method, id=uid, version=params["protocolVersion"])
                initialized = True
                send(uid, result={"protocolVersion": VERSION, "capabilities": {"tools": {}},
                                  "serverInfo": {"name": server, "version": "1"}})
            elif method == "ping":
                send(uid, result={})
            elif method == "server/discover":
                record(method, id=uid)
                error(uid, -32601, "Method not found")
            elif not ready:
                error(uid, -32002, "Not initialized")
            elif method == "tools/list":
                record(method, id=uid)
                send(uid, result={"tools": catalog})
            elif method == "tools/call":
                name, args = params["name"], params.get("arguments", {})
                record(method, id=uid, name=name, arguments=args)
                if not any(tool["name"] == name for tool in catalog):
                    error(uid, -32602, "Unknown tool")
                    continue
                case = args.get("case")
                if case == "badimage":
                    send(uid, result={"content": [{"type": "image"}]})
                    continue
                if case == "drop":
                    return
                if case == "wait":
                    continue
                if case == "gate":
                    deadline = time.monotonic() + 20
                    while not log.with_suffix(".release").exists():
                        if time.monotonic() > deadline:
                            return
                        time.sleep(0.02)
                if case == "rpc":
                    error(uid, -32603, "Fixture failure")
                    continue
                text = f"{server} {name}: {args.get('query', args.get('page', args.get('id', '')))}"
                if name == "get_index":
                    text = "Fixture refused" if case == "error" else "Error: docs index"
                if case == "quoted":
                    text = '"' * 50_000
                data = {"server": server, "tool": name, "text": text}
                send(uid, result={"content": [{"type": "text", "text": text}], "structuredContent": data,
                                  "isError": case == "error"})
            else:
                error(uid, -32601, "Method not found")
    finally:
        record("stop")


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[1] not in ("docs", "archive", "draft"):
        sys.exit(__doc__)
    serve(sys.argv[1], Path(sys.argv[2]))
