import json
import os
import subprocess
import sys

import pytest
from test_past import local, original
from test_tools import setup_tools

from notification_collector.database import connect
from notification_collector.mcp_server import dispatch
from notification_collector.processing import step


def message(method, **params):
    return {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}


def call(path, key, name, **args):
    response = dispatch(path, key, message("tools/call", name=name, arguments=args))
    return json.loads(response["result"]["content"][0]["text"])


def test_stdio(authenticated_environment):
    path, key = authenticated_environment
    requests = [
        message(
            "initialize",
            protocolVersion="2025-11-25",
            capabilities={},
            clientInfo={"name": "test", "version": "1"},
        ),
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        message("tools/list"),
        message("tools/call", name="lookup"),
        message("tools/call", name="summary"),
    ]
    p = subprocess.run(
        [sys.executable, "-m", "notification_collector.mcp_server"],
        env={
            **os.environ,
            "COLLECTOR_DB": str(path),
            "PYTHONPATH": "src",
            "COLLECTOR_QUERY_KEY": key,
        },
        input="".join(json.dumps(r) + "\n" for r in requests),
        capture_output=True,
        text=True,
        check=True,
        timeout=10,
    )
    init, discovery, a, b = map(json.loads, p.stdout.splitlines())
    assert init["result"]["protocolVersion"] == "2025-11-25"
    assert [t["name"] for t in discovery["result"]["tools"]] == ["lookup", "summary"]
    assert [json.loads(r["result"]["content"][0]["text"]) for r in (a, b)] == [
        [{"number": "42"}],
        [{"kind": "번호"}],
    ]


@pytest.fixture
def authenticated_environment(admin, path):
    key = setup_tools(admin)
    original(local(path), 1)
    assert step(path)
    return path, key


def test_access_and_limits(admin, authenticated_environment):
    path, key = authenticated_environment
    for args in ({"days": 31}, {"limit": 51}, {"limit": True}, {"fields": "body"}):
        assert "error" in dispatch(path, key, message("tools/call", name="lookup", arguments=args))
    with connect(path, write=True) as db:
        db.execute("UPDATE query_tools SET active=0 WHERE id=1")
        db.execute("UPDATE query_tools SET filter_field='number',filter_value='43' WHERE id=2")
    assert call(path, key, "summary") == []
    assert "error" in dispatch(path, key, message("tools/call", name="lookup"))
    assert len(dispatch(path, key, message("tools/list"))["result"]["tools"]) == 1
    assert "거절" in admin.get("/tools").text
    admin.post("/tools/keys/1/revoke", data={"csrf": admin.csrf})
    assert "error" in dispatch(path, key, message("tools/list"))
    assert "error" in dispatch(path, key, message("tools/call", name="summary"))
