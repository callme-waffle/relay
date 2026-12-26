from conftest import apply, preview

from notification_collector.database import connect, initialize
from notification_collector.retention import Policy, current


def test_policy(admin, path):
    for limits in ({"days": 1}, {"capacity": 500}, {"days": 3, "capacity": 1000}, {}):
        apply(admin, **limits)
        initialize(path)
        with connect(path) as db:
            assert current(db)[0] == Policy(**limits)
    for bad in ("0", "-1", "0.5", "oops"):
        assert (
            admin.post("/retention/preview", data={"csrf": admin.csrf, "days": bad}).status_code
            == 400
        )


def test_cancel_and_stale(admin, device, path):
    a = {"delivery_id": "1", "body": "한글🙂"}
    n = len('{"body":"한글🙂","delivery_id":"1"}'.encode())
    assert device.post("/notifications", json=a).status_code == 201
    html, data = preview(admin, capacity=n)
    assert "0건 · 0바이트" in html
    assert admin.post("/retention/cancel", data=data).status_code == 303
    assert admin.post("/retention/apply", data=data).status_code == 409
    html, data = preview(admin, capacity=n - 1)
    assert f"1건 · {n}바이트" in html
    assert device.post("/notifications", json=dict(a, delivery_id="2")).status_code == 201
    assert admin.post("/retention/apply", data=data).status_code == 409
    with connect(path) as db:
        assert current(db) == (Policy(), 0)
        assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 2
