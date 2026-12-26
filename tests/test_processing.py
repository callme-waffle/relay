import json

import pytest
from conftest import apply, client, preview, register
from test_ingestion import cases

from notification_collector import processing
from notification_collector.database import connect, initialize
from notification_collector.ingestion import canonical
from notification_collector.main import create_app
from notification_collector.retention import total_size

EXAMPLE = next(c for c in cases if c["id"] == "independent")
PAYLOAD = EXAMPLE["requests"][0]["input"]


def install(path, rules):
    # No lifespan here: exercise the real receipt route and drive each worker step explicitly.
    device = client(create_app(path, "ingest"))
    device.headers.update(register(path))
    with connect(path, write=True) as db:
        for n, rule in enumerate(rules, 1):
            db.execute("INSERT INTO rules(id,version,active) VALUES(?,1,1)", (n,))
            db.execute("INSERT INTO rule_versions VALUES(?,1,?,0)", (n, canonical(rule)))
    return device


@pytest.mark.parametrize("case", cases, ids=lambda c: c["id"])
def test_m1_runs(path, case):
    rules = case["rules"]
    device = install(path, rules)
    expected = case["expected"]
    for req, status in zip(case["requests"], expected["receipts"], strict=True):
        assert device.post("/notifications", json=req["input"]).json()["status"] == status
        assert processing.step(path) == (status == "accepted")
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == expected["stored"]
        assert (
            db.execute("SELECT count(*) FROM jobs WHERE status='completed'").fetchone()[0]
            == expected["jobs"]
        )
        runs = []
        for r in db.execute("""SELECT r.*,e.payload FROM rule_runs r LEFT JOIN extraction_results e
            ON r.id=e.run_id ORDER BY r.notification_id,r.rule_id"""):
            entry = {
                "rule": rules[r["rule_id"] - 1]["id"],
                "version": r["version"],
                "status": r["status"],
            }
            assert r["source"] == "new"
            if r["payload"]:
                entry["values"] = json.loads(r["payload"])
            if r["error"]:
                entry["error"] = r["error"]
            if r["status"] == "unmatched":
                assert r["action"] is None
            runs.append(entry)
        assert runs == expected["runs"]


def test_frozen_and_recovery(path, monkeypatch):
    device = install(path, EXAMPLE["rules"])
    device.post("/notifications", json=PAYLOAD)
    clock = [10]
    monkeypatch.setattr(processing, "now", lambda: clock[0])
    stale = processing.claim(path)
    with connect(path, write=True) as db:
        db.execute("INSERT INTO rule_versions VALUES(2,2,?,0)", (canonical(EXAMPLE["rules"][2]),))
        db.execute("UPDATE rules SET version=2 WHERE id=2")
        db.execute("UPDATE rules SET active=0 WHERE id!=2")
    initialize(path)
    clock[0] += processing.LEASE - 1
    assert not processing.step(path)
    clock[0] += 1
    assert processing.step(path)
    processing.run_job(path, *stale)
    assert device.post("/notifications", json=PAYLOAD).status_code == 200
    assert not processing.step(path)
    device.post("/notifications", json=dict(PAYLOAD, delivery_id="2"))
    assert processing.step(path)
    with connect(path) as db:
        assert [
            tuple(r) for r in db.execute("SELECT rule_id,version,status FROM rule_runs ORDER BY id")
        ] == [
            (1, 1, "extraction_failed"),
            (2, 1, "success"),
            (3, 1, "unmatched"),
            (2, 2, "unmatched"),
        ]


def test_retry_only_unfinished(path, monkeypatch):
    device = install(path, EXAMPLE["rules"])
    device.post("/notifications", json=PAYLOAD)
    clock = [42]
    calls = []
    process = processing.process

    def flaky(rule, *args, **kwargs):
        calls.append(rule["id"])
        if rule["id"] == 1:
            raise RuntimeError("private")
        return process(rule, *args, **kwargs)

    monkeypatch.setattr(processing, "now", lambda: clock[0])
    monkeypatch.setattr(processing, "process", flaky)
    assert processing.step(path)
    for delay in [5, 30]:
        clock[0] += delay * 1000000 - 1
        assert not processing.step(path)
        clock[0] += 1
        assert processing.step(path)
    assert not processing.step(path)
    assert calls == [1, 2, 3, 1, 1]
    with connect(path) as db:
        assert db.execute("SELECT status FROM jobs").fetchone()[0] == "failed"
        assert (
            db.execute("SELECT error FROM rule_runs WHERE rule_id=1").fetchone()[0]
            == "engine_error"
        )
        assert db.execute("SELECT count(*) FROM extraction_results").fetchone()[0] == 1


def test_retention_results(path, admin):
    device = install(path, EXAMPLE["rules"])
    original = len(canonical(PAYLOAD).encode())
    total = original + len(canonical({"phase": "배송 시작", "order_no": "4821"}).encode())
    device.post("/notifications", json=PAYLOAD)
    _, ticket = preview(admin, capacity=original)
    processing.step(path)
    assert admin.post("/retention/apply", data=ticket).status_code == 409
    with connect(path) as db:
        assert total_size(db) == total
    apply(admin, capacity=total)
    assert f"1건 · {total}바이트" in preview(admin, capacity=total - 1)[0]
    apply(admin, capacity=original)
    assert device.post("/notifications", json=PAYLOAD).status_code == 410
    device.post("/notifications", json=dict(PAYLOAD, delivery_id="2"))
    assert processing.step(path)
    with connect(path) as db:
        for table in ("jobs", "notifications", "rule_runs", "extraction_results"):
            assert not db.execute(f"SELECT * FROM {table}").fetchall()
        assert db.execute("SELECT count(*) FROM deleted_deliveries").fetchone()[0] == 2


def test_deletion_during_execution(path, admin, monkeypatch):
    device = install(path, EXAMPLE["rules"])
    device.post("/notifications", json=PAYLOAD)

    def remove(*args, **kwargs):
        apply(admin, capacity=1)
        return {"status": "success", "values": {"a": "gone"}}

    monkeypatch.setattr(processing, "process", remove)
    assert processing.step(path)
    with connect(path) as db:
        assert total_size(db) == 0
        assert db.execute("SELECT count(*) FROM rule_runs").fetchone()[0] == 0
