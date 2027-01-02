"""Shared storage checks. The process-level acceptance scenarios run separately."""

import multiprocessing
import secrets

import pytest
from test_mcp import call
from test_past import activate, local, original

from notification_collector import auth, processing
from notification_collector.database import connect, initialize
from notification_collector.main import create_app


@pytest.fixture
def path(pg_url):
    return pg_url


def boot(path, password, barrier):
    barrier.wait(timeout=15)
    create_app(path, "admin", password_file=password)


def test_concurrent_boot(path, tmp_path):
    password = tmp_path / "password"
    password.write_text(secrets.token_hex())
    ctx = multiprocessing.get_context("spawn")
    for first in (True, False):
        barrier = ctx.Barrier(2)
        processes = [ctx.Process(target=boot, args=(path, password, barrier)) for _ in range(2)]
        for process in processes:
            process.start()
        for process in processes:
            process.join(25)
            if process.is_alive():
                process.kill()
                process.join()
            assert process.exitcode == 0
        with connect(path, write=True) as db:
            assert db.execute("SELECT count(*) FROM settings WHERE name='admin'").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM retention").fetchone()[0] == 1
            if first:
                assert db.execute("SELECT count(*) FROM rules").fetchone()[0] == 0
                db.execute("INSERT INTO rules(version,active) VALUES(1,1)")
                db.execute("INSERT INTO rule_versions VALUES(1,1,'{}',0)")
            assert db.execute("SELECT count(*) FROM rules").fetchone()[0] == 1
            assert db.execute("SELECT count(*) FROM rule_versions").fetchone()[0] == 1
    assert auth.login(path, password.read_text())


def test_shared_console_and_queries(path, admin):
    import re

    activate(admin)
    form = {"csrf": admin.csrf, "name": "test"}
    key = re.search("<pre>([^<]+)", admin.post("/tools/keys", data=form).text)[1]
    tool = dict(form, rid=1, description="local", fields="number", grants=[1], active=True)
    assert admin.post("/tools/save", data=tool).status_code == 303
    original(local(path), 1)
    assert processing.step(path)
    initialize(path)
    assert call(path, key, "test") == [{"number": "42"}]
    for page in (
        "/",
        "/rules",
        "/rules/1/edit",
        "/tools",
        "/notifications?q=42",
        "/notifications/1",
        "/devices/1/receipts",
        "/retention",
        "/deliveries",
    ):
        assert admin.get(page).status_code == 200


def test_concurrent_receipt_and_frozen_version(path, admin):
    from concurrent.futures import ThreadPoolExecutor

    activate(admin)
    device = local(path)
    data = {"delivery_id": "same", "title": "안내", "body": "번호 42"}
    with ThreadPoolExecutor(6) as pool:
        results = list(pool.map(lambda _: device.post("/notifications", json=data), range(6)))
    assert sorted(r.status_code for r in results) == [200] * 5 + [201]
    assert len({r.json()["notification_id"] for r in results}) == 1
    assert device.post("/notifications", json=dict(data, body="changed")).status_code == 409
    activate(admin, rid=1, revision=1, pattern="different")
    assert processing.step(path)
    with connect(path) as db:
        assert db.execute("SELECT rule_versions FROM jobs").fetchall() == [("[[1,1]]",)]
        assert db.execute("SELECT version,status FROM rule_runs").fetchall() == [(1, "success")]
    original(local(path), "same")


def test_receipt_rollback(path, admin):
    import psycopg

    activate(admin)
    device = local(path)
    with connect(path, write=True) as db:
        db.execute("ALTER TABLE jobs ADD CONSTRAINT stop CHECK (false)")
    with pytest.raises(psycopg.errors.CheckViolation):
        original(device, 1)
    with connect(path, write=True) as db:
        for table in ("notifications", "jobs", "receipt_log", "delivery_jobs"):
            assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
        db.execute("ALTER TABLE jobs DROP CONSTRAINT stop")
    original(device, 1)


@pytest.mark.parametrize("past", [False, True])
def test_expiration_and_takeover(path, admin, monkeypatch, past):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from test_past import queue

    from notification_collector import reprocessing

    activate(admin)
    original(local(path), 1)
    module, table = processing, "jobs"
    if past:
        assert processing.step(path)
        activate(admin, rid=1, revision=1)
        queue(admin, 2, "1")
        module, table = reprocessing, "reprocess_items"
    start = Event()
    finish = Event()
    actual = module.process

    def slow(*args, **kwargs):
        start.set()
        finish.wait(10)
        return {"status": "success", "values": {"number": "stale"}}

    monkeypatch.setattr(module, "process", slow)
    with ThreadPoolExecutor(2) as pool:
        task = pool.submit(module.step, path)
        try:
            assert start.wait(5)
            assert not module.step(path)
            with connect(path, write=True) as db:
                db.execute(f"UPDATE {table} SET available_at=0")
            monkeypatch.setattr(module, "process", actual)
            assert module.step(path)
        finally:
            finish.set()
        assert task.result()
    with connect(path) as db:
        assert db.execute(f"SELECT attempts FROM {table}").fetchone()[0] == 2
        assert db.execute("SELECT payload FROM current_results").fetchall() == [
            ('{"number":"42"}',)
        ]
        assert db.execute("SELECT count(*) FROM rule_runs").fetchone()[0] == 1


def test_expired_without_successor(path, admin, monkeypatch):
    activate(admin)
    original(local(path), 1)

    def expire(*args, **kwargs):
        with connect(path, write=True) as db:
            db.execute("UPDATE jobs SET available_at=0")
        return {"status": "success", "values": {"number": "late"}}

    monkeypatch.setattr(processing, "process", expire)
    assert processing.step(path)
    with connect(path) as db:
        assert not db.execute("SELECT * FROM rule_runs").fetchall()
    assert processing.claim(path)[1] == 2


def test_claim_once_and_retry_only_after_confirmation(path, admin):
    from concurrent.futures import ThreadPoolExecutor

    from test_delivery import target

    from notification_collector import delivery

    activate(admin)
    for name in ("east", "west"):
        target(admin, name)
    original(local(path), 1)
    assert processing.step(path)
    with ThreadPoolExecutor(6) as pool:
        jobs = [job for job in pool.map(delivery.claim, [path] * 6) if job]
    assert sorted(job["id"] for job in jobs) == [1, 2]
    with connect(path, write=True) as db:
        db.execute("UPDATE delivery_jobs SET updated=0")
    with ThreadPoolExecutor(4) as pool:
        assert not any(pool.map(delivery.claim, [path] * 4))
    with connect(path) as db:
        for table in ("delivery_jobs", "delivery_attempts"):
            assert db.execute(f"SELECT status FROM {table}").fetchall() == [("uncertain",)] * 2
    retry = "/deliveries/1/retry"
    args = {"csrf": admin.csrf, "attempt": 1}
    assert admin.post(retry, data=args).status_code == 409
    assert admin.post(retry, data=dict(args, confirm=True)).status_code == 303
    assert delivery.claim(path)["attempt"] == 2
    assert not delivery.claim(path)
    assert admin.post(retry, data=dict(args, confirm=True)).status_code == 409


def paused_cleanup(path, deleted):
    import time

    from notification_collector import retention

    delete = retention.delete_rows

    def pause(*args):
        delete(*args)
        deleted.set()
        time.sleep(30)

    retention.delete_rows = pause
    retention.cleanup(path)


def test_cleanup_crash_releases_lock(path, admin):
    import time

    from notification_collector.retention import cleanup

    c = local(path)
    original(c, 1)
    with connect(path, write=True) as db:
        db.execute("UPDATE retention SET capacity=1")
    ctx = multiprocessing.get_context("spawn")
    deleted = ctx.Event()
    owner = ctx.Process(target=paused_cleanup, args=(path, deleted))
    other = ctx.Process(target=cleanup, args=(path,))
    owner.start()
    try:
        assert deleted.wait(10)
        other.start()
        deadline = time.monotonic() + 10
        while True:
            with connect(path) as db:
                if db.execute("""SELECT 1 FROM pg_locks WHERE locktype='advisory'
                               AND objid=61002 AND NOT granted""").fetchone():
                    break
            assert time.monotonic() < deadline
            time.sleep(0.05)
        with connect(path) as db:
            assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 1
    finally:
        owner.kill()
        owner.join(5)
        if other.pid:
            other.join(10)
            if other.is_alive():
                other.kill()
                other.join()
    assert other.exitcode == 0
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 0
        assert db.execute("SELECT count(*) FROM deleted_deliveries").fetchone()[0] == 1
    assert c.post("/notifications", json={"delivery_id": "1", "body": "retry"}).status_code == 410


@pytest.mark.parametrize("past", [False, True])
def test_cleanup_while_computing(path, admin, monkeypatch, past):
    from conftest import apply
    from test_past import queue

    from notification_collector import reprocessing

    activate(admin)
    original(local(path), 1)
    module = processing
    if past:
        assert processing.step(path)
        activate(admin, rid=1, revision=1)
        queue(admin, 2, "1")
        module = reprocessing

    def remove(*args, **kwargs):
        apply(admin, capacity=1)
        return {"status": "success", "values": {"number": "late"}}

    monkeypatch.setattr(module, "process", remove)
    assert module.step(path)
    with connect(path) as db:
        for table in (
            "notifications",
            "current_results",
            "jobs",
            "reprocess_items",
            "delivery_jobs",
        ):
            assert not db.execute(f"SELECT 1 FROM {table}").fetchall()
    assert admin.get("/notifications/1").status_code == 404
