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
