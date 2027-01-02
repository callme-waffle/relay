"""Release scenarios with synthetic originals and two loopback-only TLS receivers."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID

import pytest
from conftest import apply
from test_delivery import target
from test_impact import ticket
from test_m4_integration import Receiver, address
from test_mcp import call
from test_past import activate, local, original, queue
from test_rules import FORM
from test_tools import setup_tools

from notification_collector import delivery, processing, reprocessing
from notification_collector.database import connect, initialize

pytest_plugins = ("test_m4_integration",)

ALERT = {"body": "배송 시작 · 주문번호 4821 · 오늘 도착 예정"}
ORDER = dict(
    FORM,
    field="body",
    pattern="배송",
    extract_pattern=r"(?P<state>배송 시작) · 주문번호 (?P<number>\d+)",
)

pytestmark = pytest.mark.parametrize("path", ["sqlite", "postgres"], indirect=True)


def test_mixed_retries_and_selection(admin, path, receivers):
    device = local(path)
    activate(admin, **ORDER)
    activate(admin, **dict(ORDER, name="별도 실패", extract_pattern=r"운송장 (?P<number>\d+)"))
    issued = admin.post("/tools/keys", data={"name": "test", "csrf": admin.csrf})
    key = re.search("<pre>([^<]+)", issued.text)[1]
    for server, name, col in zip(receivers, ("lookup", "status"), ("number", "state"), strict=True):
        form = {
            "csrf": admin.csrf,
            "rid": 1,
            "name": name,
            "fields": col,
            "description": "test",
            "grants": 1,
            "active": True,
        }
        assert admin.post("/tools/save", data=form).status_code == 303
        target(admin, name, fields=col, url=address(server, name))

    retry = dict(ALERT, delivery_id="fixed")
    with ThreadPoolExecutor(6) as workers:
        responses = list(
            workers.map(
                lambda data: device.post("/notifications", json=data),
                [retry, ALERT, retry, retry, ALERT, retry],
            )
        )
    assert sorted(r.status_code for r in responses) == [200] * 3 + [201] * 3
    ids = [r.json()["delivery_id"] for r in responses]
    assert ids.count("fixed") == 4
    assert len({UUID(i) for i in ids if i != "fixed"}) == 2
    initialize(path)
    for _ in range(3):
        assert processing.step(path)
    assert not processing.step(path)
    with connect(path) as db:
        assert [
            tuple(row)
            for row in db.execute(
                "SELECT rule_id,status,count(*) FROM rule_runs GROUP BY rule_id,status ORDER BY rule_id"
            )
        ] == [(1, "success", 3), (2, "extraction_failed", 3)]
    assert call(path, key, "lookup") == [{"number": "4821"}] * 3
    assert call(path, key, "status") == [{"state": "배송 시작"}] * 3
    for _ in range(6):
        assert delivery.step(path)
    assert not delivery.step(path)
    for server, name, data in zip(
        receivers, ("lookup", "status"), ({"number": "4821"}, {"state": "배송 시작"}), strict=True
    ):
        assert server.received == [("/" + name, data, None)] * 3

    change = dict(
        ORDER,
        rid=1,
        revision=1,
        csrf=admin.csrf,
        active=True,
        extract_pattern=r"(?P<state>배송 시작) · (?P<number>주문번호 \d+)",
    )
    preview = admin.post("/rules/preview", data=dict(change, recent_id=2))
    assert "<dd>주문번호 4821</dd>" in preview.text
    review = admin.post("/rules/save", data=change)
    assert "변경 취소" in review.text
    assert admin.get("/rules").status_code == 200
    with connect(path) as db:
        assert db.execute("SELECT version FROM rules WHERE id=1").fetchone()[0] == 1
    assert call(path, key, "lookup") == [{"number": "4821"}] * 3
    review = admin.post("/rules/save", data=change)
    assert admin.post("/rules/save", data=dict(change, ticket=ticket(review))).status_code == 303
    assert call(path, key, "lookup") == [{"number": "4821"}] * 3
    queue(admin, 2, "2")
    assert reprocessing.step(path)
    assert [r["number"] for r in call(path, key, "lookup")] == ["4821", "주문번호 4821", "4821"]
    with connect(path) as db:
        assert [
            tuple(r)
            for r in db.execute(
                "SELECT notification_id,version FROM current_results WHERE rule_id=1 ORDER BY 1"
            )
        ] == [(1, 1), (2, 2), (3, 1)]
        assert db.execute("SELECT count(*) FROM delivery_jobs").fetchone()[0] == 6
    assert not delivery.step(path)
    assert [len(s.received) for s in receivers] == [3, 3]
    assert device.post("/notifications", json=ALERT).status_code == 201
    assert processing.step(path)
    assert call(path, key, "lookup", limit=1) == [{"number": "주문번호 4821"}]
    assert delivery.step(path) and delivery.step(path) and not delivery.step(path)
    assert [len(s.received) for s in receivers] == [4, 4]


def test_timeout_after_receipt_and_restart(admin, path, receivers, monkeypatch):
    device = local(path)
    activate(admin)
    for server, name in zip(receivers, ("slow", "fast"), strict=True):
        target(admin, name, url=address(server, name))
    original(device, 1)
    assert processing.step(path)
    normal = Receiver.do_POST
    arrived, release = Event(), Event()

    def delay(handler):
        if handler.path != "/slow":
            return normal(handler)
        body = json.loads(handler.rfile.read(int(handler.headers["Content-Length"])))
        handler.server.received.append((handler.path, body, None))
        arrived.set()
        release.wait(15)

    monkeypatch.setattr(Receiver, "do_POST", delay)
    with ThreadPoolExecutor(2) as workers:
        slow = workers.submit(delivery.step, path)
        try:
            assert arrived.wait(5)
            assert workers.submit(delivery.step, path).result(timeout=4)
            assert not slow.done()
            assert slow.result(timeout=8)
        finally:
            release.set()
    initialize(path)
    assert not delivery.step(path)
    with connect(path) as db:
        assert [
            tuple(row)
            for row in db.execute("SELECT status,attempts FROM delivery_jobs ORDER BY target")
        ] == [("uncertain", 1), ("success", 1)]
    assert [len(s.received) for s in receivers] == [1, 1]


def test_cleanup_during_replay_cannot_restore_result(admin, path, monkeypatch):
    device = local(path)
    key = setup_tools(admin)
    original(device, 1)
    assert processing.step(path)
    assert call(path, key, "lookup") == [{"number": "42"}]
    change = dict(
        FORM,
        csrf=admin.csrf,
        rid=1,
        revision=1,
        active=True,
        extract_pattern=r"(?P<kind>번호) (?P<number>\d+)",
    )
    review = admin.post("/rules/save", data=change)
    assert admin.post("/rules/save", data=dict(change, ticket=ticket(review))).status_code == 303
    queue(admin, 2, "1")
    entered, release = Event(), Event()
    process = reprocessing.process

    def pause(*args, **kwargs):
        result = process(*args, **kwargs)
        entered.set()
        release.wait(10)
        return result

    monkeypatch.setattr(reprocessing, "process", pause)
    with ThreadPoolExecutor(1) as workers:
        replay = workers.submit(reprocessing.step, path)
        try:
            assert entered.wait(5)
            apply(admin, capacity=1)
        finally:
            release.set()
        assert replay.result(timeout=5)
    initialize(path)
    assert call(path, key, "lookup") == []
    assert admin.get("/notifications/1").status_code == 404
    assert (
        device.post(
            "/notifications", json={"delivery_id": "1", "title": "안내", "body": "번호 42"}
        ).status_code
        == 410
    )
    with connect(path) as db:
        for table in ("notifications", "reprocess_items", "current_results", "delivery_jobs"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
