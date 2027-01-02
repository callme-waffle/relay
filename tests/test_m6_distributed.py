"""Acceptance tests with two independent TLS servers and two worker processes."""

import json
import os
import signal
import socket
import ssl
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPSConnection
from pathlib import Path
from threading import Barrier, Event

import pytest
from conftest import apply, register
from test_delivery import target
from test_m4_integration import Receiver, address
from test_past import activate, queue

from notification_collector.database import connect

pytest_plugins = ("test_m4_integration",)


def until(predicate, timeout=15):
    deadline = time.monotonic() + timeout
    while not (value := predicate()):
        assert time.monotonic() < deadline, "Timed out waiting for a process checkpoint"
        time.sleep(0.05)
    return value


@pytest.fixture
def path(pg_url):
    return pg_url


class Cluster:
    def __init__(self, path, folder, cert, headers):
        self.path = path
        self.folder = folder
        self.context = ssl.create_default_context(cafile=str(cert))
        self.headers = {**headers, "Content-Type": "application/json"}
        self.ports = []
        self.children = []

    def query(self, sql):
        with connect(self.path, write=True) as db:
            return db.execute(sql).fetchall()

    def post(self, index, number="same", body="번호 42"):
        data = {"title": "안내", "body": body}
        if number is not None:
            data["delivery_id"] = number
        conn = HTTPSConnection("localhost", self.ports[index], context=self.context, timeout=8)
        try:
            conn.request("POST", "/notifications", json.dumps(data).encode(), self.headers)
            response = conn.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if response.status < 500 else {}
        finally:
            conn.close()

    def owner(self, name):
        file = self.folder / name
        pid = until(lambda: file.exists() and file.read_text())
        return next(p for p in self.children[2:] if str(p.pid) == pid)

    def running(self):
        assert len({p.pid for p in self.children if p.poll() is None}) == 4

    def stop(self):
        for p in self.children:
            if p.poll() is None:
                p.terminate()
                p.send_signal(signal.SIGCONT)
        for p in self.children:
            try:
                p.wait(timeout=8)
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait()


@pytest.fixture
def cluster(path, admin, tmp_path, servers, request):
    if getattr(request, "param", None) == "frequent-cleanup":
        (tmp_path / "frequent-cleanup").touch()
    pair, cert = servers
    activate(admin)
    c = Cluster(path, tmp_path, cert, register(path))
    env = dict(
        os.environ,
        PYTHONPATH="src",
        COLLECTOR_DB=path,
        CERT_DIR=str(cert.parent),
        LISTEN_HOST="127.0.0.1",
        SSL_CERT_FILE=str(cert),
        TEST_CONTROL=str(tmp_path),
        TEST_RECEIVER=str(pair[0].server_port),
    )
    try:
        for _ in range(2):
            with socket.socket() as sock:
                sock.bind(("127.0.0.1", 0))
                port = sock.getsockname()[1]
                c.ports.append(port)
            c.children.append(
                subprocess.Popen(
                    [sys.executable, "-m", "notification_collector", "ingest-only"],
                    env=dict(env, PORT=str(port)),
                )
            )
        for _ in range(2):
            c.children.append(
                subprocess.Popen(
                    [sys.executable, str(Path(__file__).with_name("m6_worker.py"))], env=env
                )
            )
        for p in c.children[2:]:
            until((tmp_path / f"ready-{p.pid}").exists)
        for port in c.ports:

            def ready(port=port):
                with socket.socket() as sock:
                    return sock.connect_ex(("127.0.0.1", port)) == 0

            until(ready)
        c.running()
        yield c
    finally:
        c.stop()


def test_simultaneous_receipts(cluster):
    c = cluster
    barrier = Barrier(2)

    def send(index):
        barrier.wait(timeout=5)
        return c.post(index)

    with ThreadPoolExecutor(2) as pool:
        replies = list(pool.map(send, [0, 1]))
    assert sorted(code for code, _ in replies) == [200, 201]
    assert len({data["notification_id"] for _, data in replies}) == 1
    assert c.query("SELECT count(*) FROM notifications") == [(1,)]
    assert c.query("SELECT rule_versions FROM jobs") == [("[[1,1]]",)]
    until(lambda: c.query("SELECT status FROM jobs") == [("completed",)])
    c.running()


def test_conflict_and_missing_number(cluster):
    c = cluster
    assert c.post(0)[0] == 201
    assert c.post(1, body="번호 43")[0] == 409
    responses = [c.post(i, None) for i in (0, 1)]
    assert [code for code, _ in responses] == [201, 201]
    assert len({data["delivery_id"] for _, data in responses}) == 2
    assert c.query("SELECT count(*) FROM notifications") == [(3,)]
    c.running()


def test_job_insert_failure(cluster):
    c = cluster
    with connect(c.path, write=True) as db:
        db.execute("""CREATE FUNCTION fail_job() RETURNS trigger LANGUAGE plpgsql AS $$
            BEGIN RAISE EXCEPTION 'injected'; END $$;
            CREATE TRIGGER fail_job BEFORE INSERT ON jobs FOR EACH ROW EXECUTE FUNCTION fail_job()""")
    assert c.post(0)[0] == 500
    for table in ("notifications", "jobs", "receipt_log"):
        assert not c.query(f"SELECT 1 FROM {table}")
    with connect(c.path, write=True) as db:
        db.execute("DROP TRIGGER fail_job ON jobs")
    assert c.post(1)[0] == 201
    assert c.query("SELECT count(*) FROM jobs") == [(1,)]
    c.running()


def test_worker_handoff(cluster, admin, servers):
    c = cluster
    (c.folder / "new").touch()
    assert c.post(0)[0] == 201
    owner = c.owner("new.owner")
    until(lambda: c.query("SELECT attempts,status FROM jobs") == [(2, "completed")], timeout=75)
    owner.send_signal(signal.SIGCONT)
    until((c.folder / "new.returned").exists)
    assert c.query("SELECT status FROM rule_runs") == [("success",)]
    assert c.query("SELECT payload FROM current_results") == [('{"number":"42"}',)]
    activate(admin, rid=1, revision=1)
    receiver = servers[0][0]
    receiver.received = []
    receiver.status = 200
    target(admin, url=address(receiver, "past"))
    (c.folder / "past").touch()
    queue(admin, 2, "1")
    owner = c.owner("past.owner")
    with connect(c.path, write=True) as db:
        db.execute("UPDATE reprocess_items SET available_at=0")
    until(lambda: c.query("SELECT attempts,status FROM reprocess_items") == [(2, "success")])
    owner.send_signal(signal.SIGCONT)
    until((c.folder / "past.returned").exists)
    assert c.query("SELECT version,payload FROM current_results") == [(2, '{"number":"42"}')]
    assert not c.query("SELECT * FROM delivery_jobs")
    assert not receiver.received
    c.running()


@pytest.mark.parametrize("crash", [False, True])
def test_lost_response(cluster, admin, servers, monkeypatch, crash):
    c = cluster
    receiver = servers[0][0]
    arrivals = []
    release = Event()

    def disconnect(self):
        arrivals.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        if crash:
            release.wait(10)
        self.close_connection = True

    monkeypatch.setattr(Receiver, "do_POST", disconnect)
    target(admin, url=address(receiver, "lost"))
    assert c.post(1)[0] == 201
    try:
        until(lambda: arrivals)
        if crash:
            sender = c.owner("sending")
            sender.kill()
            sender.wait(timeout=5)
            with connect(c.path, write=True) as db:
                db.execute("UPDATE delivery_jobs SET updated=0 WHERE status='sending'")
    finally:
        release.set()
    until(lambda: c.query("SELECT status,attempts FROM delivery_jobs") == [("uncertain", 1)])
    time.sleep(1.2)
    assert c.query("SELECT status FROM delivery_attempts") == [("uncertain",)]
    assert arrivals == [{"number": "42"}]
    assert sum(p.poll() is None for p in c.children) == 4 - int(crash)


@pytest.mark.parametrize("cluster", ["frequent-cleanup"], indirect=True)
def test_cleanup_race(cluster, admin):
    c = cluster
    (c.folder / "cleanup").touch()
    owner = c.owner("cleanup.owner")
    until(
        lambda: c.query("""SELECT 1 FROM pg_locks WHERE locktype='advisory'
                             AND objid=61002 AND NOT granted""")
    )
    owner.send_signal(signal.SIGCONT)
    until(
        lambda: (
            not c.query("""SELECT 1 FROM pg_locks WHERE locktype='advisory'
                             AND objid=61002 AND NOT granted""")
        )
    )
    (c.folder / "new").touch()
    assert c.post(1)[0] == 201
    owner = c.owner("new.owner")
    apply(admin, capacity=1)
    owner.send_signal(signal.SIGCONT)
    until((c.folder / "new.returned").exists)
    assert c.post(0)[0] == 410
    assert admin.get("/notifications/1").status_code == 404
    for table in ("notifications", "jobs", "current_results", "rule_runs", "delivery_jobs"):
        assert not c.query(f"SELECT 1 FROM {table}")
    c.running()
