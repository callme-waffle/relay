import secrets

from conftest import client, csrf

from notification_collector.main import create_app


def test_boot_and_restart(tmp_path, path):
    password = tmp_path / "initial"
    first = secrets.token_hex()
    password.write_text(first)
    assert not path.exists()
    app = create_app(path, "admin", password_file=password, networks="127.0.0.1,192.0.2.0/28")
    c = client(app)
    assert c.get("/").headers["location"] == "/login"
    assert c.get("/static/style.css").status_code == 200
    assert c.post("/login", data={"password": "wrong"}).status_code == 401
    assert client(app, "192.0.2.14").get("/login").status_code == 200
    assert (
        client(app, "192.0.2.16")
        .get("/login", headers={"X-Forwarded-For": "127.0.0.1"})
        .status_code
        == 403
    )
    password.write_text(secrets.token_hex())
    c = client(create_app(path, "admin", password_file=password))
    assert c.post("/login", data={"password": first}).status_code == 303
    assert c.post("/logout", data={"csrf": "wrong"}).status_code == 403
    assert c.post("/logout", data={"csrf": csrf(c.get("/").text)}).status_code == 303
    assert c.get("/").status_code == 303


def test_ingest_has_no_console(ingest):
    assert ingest.get("/login").status_code == 404
    assert ingest.get("/openapi.json").status_code == 404


def test_ingest_only_then_standalone_worker(path, admin, tmp_path):
    import os
    import subprocess
    import sys
    import time

    from conftest import register
    from test_past import activate, original

    from notification_collector.database import connect

    activate(admin)
    with client(create_app(path, "ingest-only")) as device:
        device.headers.update(register(path))
        original(device, 1)
        assert device.get("/login").status_code == 404
        time.sleep(0.6)
        with connect(path) as db:
            assert db.execute("SELECT status,attempts FROM jobs").fetchone()[:] == ("pending", 0)
            assert not db.execute("SELECT * FROM rule_runs").fetchall()
        env = dict(os.environ, COLLECTOR_DB=str(path), PYTHONPATH="src", CERT_DIR=str(tmp_path))
        worker = subprocess.Popen(
            [sys.executable, "-m", "notification_collector", "worker"], env=env
        )
        try:
            deadline = time.monotonic() + 10
            while True:
                with connect(path) as db:
                    if db.execute("SELECT status FROM jobs").fetchone()[0] == "completed":
                        break
                assert worker.poll() is None and time.monotonic() < deadline
                time.sleep(0.05)
        finally:
            worker.terminate()
            worker.wait(timeout=10)
        assert worker.returncode == 0
