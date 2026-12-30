import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import UUID

import pytest
from conftest import register

from notification_collector.database import connect

fixtures = Path(__file__).parent / "fixtures/m1"
cases = [
    c
    for f in fixtures.glob("*.json")
    if f.name != "device-sanitized.json"
    for c in json.loads(f.read_text())
]
sample = {"delivery_id": "a", "body": "  예시 🎓  "}


def counts(path):
    with connect(path) as db:
        return tuple(
            db.execute(
                "SELECT (SELECT count(*) FROM notifications),(SELECT count(*) FROM jobs)"
            ).fetchone()
        )


@pytest.mark.parametrize("case", cases, ids=lambda c: c["id"])
def test_m1(case, device, path):
    e = case["expected"]
    receipts = [
        device.post("/notifications", json=req["input"]).json()["status"]
        for req in case["requests"]
    ]
    assert receipts == e["receipts"]
    assert counts(path) == (e["stored"], e["jobs"])
    with connect(path) as db:
        assert [
            json.loads(row[0])
            for row in db.execute("SELECT payload FROM notifications ORDER BY id")
        ] == [r["input"] for r, status in zip(case["requests"], receipts) if status == "accepted"]


def test_rejections(path, ingest):
    assert ingest.post("/notifications", json=sample).status_code == 401
    ingest.headers.update(register(path))
    for x in [
        {},
        {"title": "a", "delivery_id": ""},
        dict(sample, delivery_id="  "),
        dict(sample, delivery_id=1),
        {"delivery_id": "x", "body": "  "},
        dict(sample, delivery_id=None),
        dict(sample, received_at="2026-01-01T12:00:00"),
        dict(sample, device_id="x"),
        dict(sample, app=123),
        dict(sample, received_at=""),
        dict(sample, sender=[]),
    ]:
        assert ingest.post("/notifications", json=x).status_code == 422
    assert (
        ingest.post(
            "/notifications",
            content=b'{"delivery_id":"a","body":"b","body":"a"}',
            headers={"Content-Type": "application/json"},
        ).status_code
        == 422
    )
    assert counts(path) == (0, 0)


def test_missing_delivery_id_is_unique_and_reusable(device, path):
    payload = {"title": "a"}
    first = device.post("/notifications", json=payload)
    second = device.post("/notifications", json=payload)
    assert first.status_code == second.status_code == 201
    ids = [r.json()["delivery_id"] for r in (first, second)]
    assert len(set(ids)) == 2 and all(UUID(value).version == 4 for value in ids)
    assert first.json()["notification_id"] != second.json()["notification_id"]
    with connect(path) as db:
        rows = db.execute(
            "SELECT delivery_id,payload,size FROM notifications ORDER BY id"
        ).fetchall()
        for row, value in zip(rows, ids, strict=True):
            assert row["delivery_id"] == value
            assert json.loads(row["payload"]) == {**payload, "delivery_id": value}
            assert row["size"] == len(row["payload"].encode())
    retry = device.post("/notifications", json={**payload, "delivery_id": ids[0]})
    assert retry.status_code == 200 and retry.json()["status"] == "duplicate"
    assert retry.json()["notification_id"] == first.json()["notification_id"]
    assert (
        device.post("/notifications", json={"title": "b", "delivery_id": ids[0]}).status_code == 409
    )
    assert counts(path) == (2, 2)


def test_concurrent_missing_ids_are_independent(device, path):
    with ThreadPoolExecutor(6) as pool:
        responses = list(
            pool.map(lambda _: device.post("/notifications", json={"body": "동일 알림"}), range(10))
        )
    assert all(r.status_code == 201 for r in responses)
    assert len({r.json()["delivery_id"] for r in responses}) == 10
    assert counts(path) == (10, 10)


def test_identity(path, device):
    a = device.post("/notifications", json=sample)
    b = device.post(
        "/notifications",
        content=json.dumps(dict(reversed(list(sample.items())))),
        headers={"Content-Type": "application/json"},
    )
    assert (a.status_code, b.status_code) == (201, 200)
    assert a.json()["notification_id"] == b.json()["notification_id"]
    for changed in [
        dict(sample, sender=None),
        dict(sample, sender=""),
        dict(sample, body=sample["body"].strip()),
    ]:
        assert device.post("/notifications", json=changed).status_code == 409
    assert device.post("/notifications", headers=register(path), json=sample).status_code == 201
    assert counts(path) == (2, 2)


def test_concurrent(device, path):
    with ThreadPoolExecutor(8) as pool:
        results = list(
            pool.map(lambda _: device.post("/notifications", json=sample).status_code, range(12))
        )
    assert sorted(results) == [200] * 11 + [201]
    assert counts(path) == (1, 1)


def test_rollback(device, path):
    with connect(path, write=True) as db:
        db.execute(
            "CREATE TRIGGER stop BEFORE INSERT ON jobs BEGIN SELECT RAISE(ABORT,'test'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        device.post("/notifications", json=sample)
    assert counts(path) == (0, 0)
