import pytest
from test_past import activate, local, original

from notification_collector import delivery, processing
from notification_collector.database import connect


def target(admin, name="east", **kw):
    data = {
        "csrf": admin.csrf,
        "name": name,
        "rid": 1,
        "url": "https://" + name + ".invalid/test",
        "method": "POST",
        "fields": "number",
        "active": True,
    }
    assert admin.post("/targets/save", data={**data, **kw}).status_code == 303


def test_independent_and_manual(admin, path, monkeypatch):
    activate(admin)
    c = local(path)
    original(c, 0)
    target(admin)
    target(admin, "west")
    processing.step(path)
    assert not delivery.step(path)
    original(c, 1)
    processing.step(path)
    sent = []

    def send(job, check):
        assert check() and job["data"] == {"number": "42"}
        sent.append(job["url"])
        return ("uncertain", None) if len(sent) == 1 else ("success", 200)

    monkeypatch.setattr(delivery, "transmit", send)
    assert delivery.step(path) and delivery.step(path) and not delivery.step(path)
    assert len(set(sent)) == 2 and "중복 전송 위험" in admin.get("/deliveries").text
    args = {"csrf": admin.csrf, "attempt": 1}
    assert admin.post("/deliveries/1/retry", data=args).status_code == 409
    assert admin.post("/deliveries/1/retry", data=dict(args, confirm=True)).status_code == 303
    assert delivery.step(path) and sent[2] == sent[0]
    assert admin.post("/deliveries/1/retry", data=dict(args, confirm=True)).status_code == 409


def test_recovery_and_revocation(admin, path):
    activate(admin)
    c = local(path)
    target(admin)
    target(admin, "west")
    original(c, 1)
    processing.step(path)
    assert delivery.claim(path)
    with connect(path, write=True) as db:
        db.execute("UPDATE delivery_jobs SET updated=0 WHERE status='sending'")
        db.execute("UPDATE delivery_targets SET active=0")
    assert not delivery.claim(path)
    with connect(path) as db:
        assert [r[0] for r in db.execute("SELECT status FROM delivery_jobs ORDER BY id")] == [
            "uncertain",
            "skipped",
        ]


def test_restricted_addresses():
    for address in ["127.0.0.1", "169.254.169.254", "::1", "100.0.0.1", "10.0.0.1"]:
        with pytest.raises(ValueError):
            delivery.dial(address, 443)
