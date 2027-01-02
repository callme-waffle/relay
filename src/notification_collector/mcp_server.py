"""Local MCP over stdio. One credential per process, checked on every request."""

import json
import os
import sys

from .auth import digest
from .database import ERRORS, connect, initialize, now
from .retention import DAY
from .version import VERSION

PROTOCOL = "2025-11-25"
TOOLS = """SELECT t.* FROM query_tools t JOIN tool_permissions p ON p.tool=t.id
 WHERE p.credential=? AND t.active=1 ORDER BY t.name"""


def describe(t):
    return {
        "name": t["name"],
        "description": t["description"],
        "annotations": {"readOnlyHint": True},
        "inputSchema": {
            "type": "object",
            "additionalProperties": False,
            "properties": {
                "days": {"type": "integer", "minimum": 1, "maximum": t["days"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": t["max_rows"]},
            },
        },
    }


def lookup(db, t, args):
    days = args.get("days", t["days"])
    limit = args.get("limit", t["max_rows"])
    if (
        args.keys() - {"days", "limit"}
        or type(days) is not int
        or type(limit) is not int
        or not 1 <= days <= t["days"]
        or not 1 <= limit <= t["max_rows"]
    ):
        raise ValueError
    fields = json.loads(t["fields"])
    results = []
    instant = now()
    for row in db.execute(
        """SELECT c.payload FROM current_results c JOIN notifications n
        ON n.id=c.notification_id WHERE c.rule_id=? AND c.status='success'
        AND n.stored_at BETWEEN ? AND ? ORDER BY n.stored_at DESC,n.id DESC""",
        (t["rule_id"], instant - days * DAY, instant),
    ):
        data = json.loads(row[0])
        if t["filter_field"] and data.get(t["filter_field"]) != t["filter_value"]:
            continue
        selected = {k: data[k] for k in fields if k in data}
        if selected:
            results.append(selected)
        if len(results) >= limit:
            break
    return results


def dispatch(path, key, message):
    if (
        not isinstance(message, dict)
        or message.get("jsonrpc") != "2.0"
        or not isinstance(message.get("method"), str)
    ):
        return {
            "jsonrpc": "2.0",
            "id": None,
            "error": {"code": -32600, "message": "Invalid request"},
        }
    if "id" not in message:
        return None
    response = {"jsonrpc": "2.0", "id": message["id"]}

    def fail(code, text):
        return {**response, "error": {"code": code, "message": text}}

    method = message["method"]
    params = message.get("params", {})
    if not isinstance(params, dict):
        return fail(-32602, "Invalid params")
    with connect(path, write=method in ("tools/list", "tools/call")) as db:
        user = db.execute(
            "SELECT id FROM query_credentials WHERE digest=?", (digest(key),)
        ).fetchone()
        if not user:
            return fail(-32001, "Unauthorized")
        if method == "initialize":
            version = params.get("protocolVersion")
            return {
                **response,
                "result": {
                    "protocolVersion": version
                    if version in ("2024-11-05", "2025-03-26", "2025-06-18", PROTOCOL)
                    else PROTOCOL,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "notification-collector", "version": VERSION},
                },
            }
        if method == "ping":
            return {**response, "result": {}}
        if method not in ("tools/list", "tools/call"):
            return fail(-32601, "Method not found")
        tools = db.execute(TOOLS, (user[0],)).fetchall()
        tool = None
        count = 0
        status = "success"
        if method == "tools/list":
            count = len(tools)
            response["result"] = {"tools": [describe(t) for t in tools]}
        else:
            tool = next((t for t in tools if t["name"] == params.get("name")), None)
            args = params.get("arguments", {})
            try:
                if not tool or not isinstance(args, dict):
                    raise ValueError
                data = lookup(db, tool, args)
                count = len(data)
                response["result"] = {
                    "content": [{"type": "text", "text": json.dumps(data, ensure_ascii=False)}]
                }
            except ValueError:
                status = "rejected"
                response = fail(-32602, "Tool or arguments not allowed")
        db.execute(
            "INSERT INTO query_history(created_at,credential,tool,method,status,count) VALUES(?,?,?,?,?,?)",
            (now(), user[0], tool["id"] if tool else None, method, status, count),
        )
        return response


def serve():
    path = os.environ["COLLECTOR_DB"]
    key = os.environ.pop("COLLECTOR_QUERY_KEY", "")
    if not key:
        raise SystemExit("조회 키를 설정하세요.")
    initialize(path)
    for line in sys.stdin.buffer:
        try:
            response = dispatch(path, key, json.loads(line))
        except (ValueError, RecursionError):
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": "Parse error"},
            }
        except ERRORS:
            response = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32603, "message": "Internal error"},
            }
        if response is not None:
            print(json.dumps(response), flush=True)


if __name__ == "__main__":
    serve()
