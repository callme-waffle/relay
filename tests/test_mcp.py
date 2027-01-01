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
from notification_collector.version import VERSION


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
    assert init["result"]["serverInfo"]["version"] == VERSION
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


def test_local_scope_and_expiry(admin, path, monkeypatch):
    import re

    from conftest import apply
    from test_past import activate, queue

    from notification_collector import reprocessing, retention

    device = local(path)
    original(device, 1, "번호 0042 private")
    key = setup_tools(admin)
    other = re.search(
        "<pre>([^<]+)", admin.post("/tools/keys", data={"name": "second", "csrf": admin.csrf}).text
    )[1]
    assert dispatch(path, other, message("tools/list"))["result"]["tools"] == []
    assert "error" in dispatch(path, other, message("tools/call", name="lookup"))
    queue(admin, numbers="1")
    assert reprocessing.step(path)
    activate(admin, name="다른 규칙", extract_pattern="(?P<number>private)")
    original(device, 2, "번호 7777 private")
    assert step(path)
    assert call(path, key, "lookup", limit=1) == [{"number": "7777"}]
    assert call(path, key, "lookup") == [{"number": "7777"}, {"number": "0042"}]
    assert call(path, key, "summary") == [{"kind": "번호"}] * 2
    with connect(path, write=True) as db:
        db.execute("UPDATE notifications SET stored_at=0 WHERE id=1")
    assert call(path, key, "lookup") == [{"number": "7777"}]
    apply(admin, capacity=1)
    assert not call(path, key, "lookup")
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM reprocess_items").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM query_history").fetchone()[0] > 0
    future = retention.now() + retention.DAY * 31
    monkeypatch.setattr(retention, "now", lambda: future)
    retention.cleanup(path)
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM query_history").fetchone()[0] == 0
