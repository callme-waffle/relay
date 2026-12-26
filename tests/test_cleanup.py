import pytest
from conftest import apply, client, preview

from notification_collector.database import connect
from notification_collector.ingestion import canonical
from notification_collector.main import create_app
from notification_collector.retention import DAY, cleanup

START = 20000 * DAY


def item(n):
    return {"delivery_id": str(n), "body": "가상 원본"}


SIZE = len(canonical(item(1)).encode())


@pytest.fixture
def clock(monkeypatch):
    state = [START]
    monkeypatch.setattr("notification_collector.retention.now", lambda: state[0])
    monkeypatch.setattr("notification_collector.ingestion.now", lambda: state[0])
    return state


def ids(path):
    with connect(path) as db:
        result = [r[0] for r in db.execute("SELECT id FROM notifications ORDER BY id")]
        assert result == [
            r[0] for r in db.execute("SELECT notification_id FROM jobs ORDER BY notification_id")
        ]
        return result


def send(device, n):
    assert device.post("/notifications", json=item(n)).status_code == 201


def test_forever_and_change(clock, admin, device, path):
    send(device, 1)
    clock[0] += 1000 * DAY
    send(device, 2)
    assert ids(path) == [1, 2]
    page, data = preview(admin, days=2)
    assert f"1건 · {SIZE}바이트" in page
    assert admin.post("/retention/apply", data=data).status_code == 303
    assert ids(path) == [2]
    assert admin.get("/notifications/1").status_code == 404
    assert "/notifications/1" not in admin.get("/notifications").text
    assert device.post("/notifications", json=item(1)).status_code == 410
    assert device.post("/notifications", json=dict(item(1), body="다른 내용")).status_code == 410
    with connect(path) as db:
        r = db.execute("SELECT * FROM deleted_deliveries").fetchone()
        assert r.keys() == ["digest", "expires"] and len(r[0]) == 64 and r[1] == clock[0] + 30 * DAY
    apply(admin)
    clock[0] += 30 * DAY - 1
    assert device.post("/notifications", json=item(1)).status_code == 410
    clock[0] += 1
    send(device, 1)
    assert ids(path) == [2, 3]
    with connect(path) as db:
        assert not db.execute("SELECT * FROM deleted_deliveries").fetchall()


@pytest.mark.parametrize("both", [True, False])
def test_capacity_first(clock, admin, device, path, both):
    apply(admin, capacity=2 * SIZE, **({"days": 1} if both else {}))
    send(device, 1)
    send(device, 2)
    assert ids(path) == [1, 2]
    send(device, 3)
    assert ids(path) == [2, 3]
    clock[0] += DAY
    cleanup(path)
    assert ids(path) == ([] if both else [2, 3])


@pytest.mark.parametrize("both", [True, False])
def test_age_first_at_restart(clock, admin, device, path, both):
    apply(admin, days=1, **({"capacity": 2 * SIZE} if both else {}))
    send(device, 1)
    clock[0] += DAY - 1
    send(device, 2)
    assert ids(path) == [1, 2]
    clock[0] += 1
    with client(create_app(path, "ingest")):
        assert ids(path) == [2]
    send(device, 3)
    send(device, 4)
    assert ids(path) == ([3, 4] if both else [2, 3, 4])


def test_oversized(clock, admin, device, path):
    apply(admin, capacity=SIZE - 1)
    send(device, 1)
    assert ids(path) == []
    assert device.post("/notifications", json=item(1)).status_code == 410


def test_periodic_without_new_writes(clock, admin, device, path, monkeypatch):
    import time

    monkeypatch.setattr("notification_collector.retention.INTERVAL", 0.05)
    apply(admin, days=1)
    send(device, 1)
    clock[0] += DAY
    with client(create_app(path, "ingest")) as restarted:
        assert ids(path) == []
        restarted.headers.update(device.headers)
        send(restarted, 2)
        clock[0] += DAY
        deadline = time.monotonic() + 3
        while ids(path) and time.monotonic() < deadline:
            time.sleep(0.05)
        assert ids(path) == []
