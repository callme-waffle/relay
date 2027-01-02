import json
import sys
from pathlib import Path

import pytest
from conftest import client
from test_delivery import target
from test_mcp import call, message
from test_past import local, original
from test_tools import setup_tools

from notification_collector import delivery, processing, rule_engine
from notification_collector.database import connect
from notification_collector.mcp_server import dispatch

pytestmark = pytest.mark.parametrize("path", ["sqlite", "postgres"], indirect=True)


def test_revoke_and_disabled_destination(admin, path, monkeypatch):
    device = local(path)
    key = setup_tools(admin)
    target(admin)
    original(device, 1)
    assert processing.step(path)
    assert call(path, key, "lookup") == [{"number": "42"}]
    target(admin, edit=1, revision=1, active=False)
    monkeypatch.setattr(delivery, "transmit", unexpected_delivery)
    assert not delivery.step(path)
    for route in ("/devices/1/revoke", "/tools/keys/1/revoke"):
        assert admin.post(route, data={"csrf": admin.csrf}).status_code == 303
    assert device.post("/notifications", json={"body": "new"}).status_code == 401
    for method in ("tools/list", "tools/call"):
        assert dispatch(path, key, message(method, name="lookup"))["error"]["code"] == -32001
    outsider = client(admin.app, "192.0.2.10")
    outsider.cookies.update(admin.cookies)
    for route in ("/", "/devices", "/tools", "/notifications/1"):
        assert outsider.get(route).status_code == 403
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM receipt_log").fetchone()[0] == 1
        assert db.execute("SELECT status FROM delivery_jobs").fetchone()[0] == "skipped"
        assert not db.execute("SELECT 1 FROM delivery_attempts").fetchone()


def unexpected_delivery(*_):
    raise AssertionError("Stopped connection attempted delivery")


def test_notification_is_only_data(admin, path, monkeypatch, caplog):
    device = local(path)
    key = setup_tools(admin)
    target(admin)
    marker = "synthetic-body-unique"
    body = f"번호 4821 {marker} https://alternate.invalid/receive --help"
    original(device, 1, body)
    run = rule_engine.subprocess.run
    commands = []

    def observe(args, **kw):
        commands.append(args)
        assert not kw.get("shell")
        assert json.loads(kw["input"])[1]["body"] == body
        return run(args, **kw)

    monkeypatch.setattr(rule_engine.subprocess, "run", observe)
    assert processing.step(path)
    assert commands == [[sys.executable, str(Path(rule_engine.__file__).resolve())]]
    sent = []

    def observe_delivery(job, check):
        assert check()
        sent.append((job["method"], job["url"], job["data"]))
        return "success", 200

    monkeypatch.setattr(delivery, "transmit", observe_delivery)
    assert delivery.step(path)
    assert sent == [("POST", "https://east.invalid/test", {"number": "4821"})]
    assert call(path, key, "lookup") == [{"number": "4821"}]
    assert "error" in dispatch(
        path, key, message("tools/call", name="lookup", arguments={"x": marker})
    )
    observed = [admin.get(p).text for p in ("/devices/1/receipts", "/tools", "/deliveries")]
    with connect(path) as db:
        for table in ("receipt_log", "query_history", "delivery_jobs", "delivery_attempts"):
            rows = [tuple(row) for row in db.execute(f"SELECT * FROM {table}")]
            assert rows
            observed.append(str(rows))
    for secret in (marker, key, device.headers["authorization"].split()[1]):
        assert all(secret not in value for value in [*observed, caplog.text])
