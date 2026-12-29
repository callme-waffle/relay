import re

from conftest import apply, client, register
from test_rules import FORM

from notification_collector import processing, reprocessing
from notification_collector.database import connect
from notification_collector.main import create_app


def original(device, n, body="번호 42"):
    assert (
        device.post(
            "/notifications", json={"delivery_id": str(n), "title": "안내", "body": body}
        ).status_code
        == 201
    )


def activate(admin, **changes):
    assert (
        admin.post(
            "/rules/save", data={**FORM, "csrf": admin.csrf, "active": True, **changes}
        ).status_code
        == 303
    )


def compare(admin, revision=1, **selection):
    page = admin.post(
        "/rules/1/past/preview", data={"csrf": admin.csrf, "revision": revision, **selection}
    )
    assert page.status_code == 200
    return page.text, {
        "csrf": admin.csrf,
        "token": re.search('name="token" value="([^"]+)"', page.text)[1],
    }


def test_compare(admin, device, path):
    for n in range(3):
        original(device, n)
    activate(admin)
    original(device, 4)
    assert "원본 선택" in admin.get("/rules/1/past?revision=1").text
    page, _ = compare(admin, selected=[2, 4])
    assert "예상 처리 1건" in page and "number = 42" in page and "원본 #2" in page
    assert "예상 처리 3건" in compare(admin, start="1970-01-01", end="2099-01-01")[0]
    with connect(path) as db:
        assert not db.execute("SELECT * FROM current_results WHERE notification_id<=3").fetchall()


def queue(admin, revision=1, numbers="2"):
    _, args = compare(admin, revision, numbers=numbers)
    result = admin.post("/rules/1/past/run", data=args)
    assert result.status_code == 303
    assert admin.post("/rules/1/past/run", data=args).status_code == 409
    return result.headers["location"]


def local(path):
    c = client(create_app(path, "ingest"))
    c.headers.update(register(path))
    return c


def current(path):
    with connect(path) as db:
        return [
            tuple(r)
            for r in db.execute(
                "SELECT notification_id,version,status FROM current_results ORDER BY 1"
            )
        ]


def test_selected_and_retry(admin, path):
    c = local(path)
    activate(admin, pattern="다른 조건")
    for n in range(3):
        original(c, n)
        processing.step(path)
    activate(admin, rid=1, revision=1)
    queue(admin, 2)
    assert reprocessing.step(path)
    assert current(path) == [(1, 1, "unmatched"), (2, 2, "success"), (3, 1, "unmatched")]
    activate(admin, rid=1, revision=2, extract_pattern="(?P<number>X)")
    url = queue(admin, 3)
    reprocessing.step(path)
    assert current(path)[1] == (2, 2, "success") and "실패 1" in admin.get(url).text
    assert admin.post(url + "/retry", data={"csrf": admin.csrf}).status_code == 303
    assert reprocessing.step(path) and "시도 2회" in admin.get(url).text
    activate(admin, rid=1, revision=3, pattern="다름")
    queue(admin, 4)
    reprocessing.step(path)
    assert current(path)[1] == (2, 4, "unmatched")


def test_deleted_during_batch(admin, path, monkeypatch):
    original(local(path), 1)
    activate(admin)
    url = queue(admin, numbers="1")

    def remove(*a, **kw):
        apply(admin, capacity=1)
        return {"status": "success", "values": {"number": "gone"}}

    monkeypatch.setattr(reprocessing, "process", remove)
    assert reprocessing.step(path)
    assert not current(path) and "건너뜀 1" in admin.get(url).text


def test_frozen_batch_and_stale_write(admin, path):
    original(local(path), 1)
    activate(admin)
    url = queue(admin, numbers="1")
    activate(admin, rid=1, revision=1, pattern="다른 조건")
    queue(admin, 2, "1")
    with connect(path, write=True) as db:
        db.execute("UPDATE reprocess_items SET available_at=9223372036854775807 WHERE batch=1")
    assert reprocessing.step(path)
    with connect(path, write=True) as db:
        db.execute("UPDATE reprocess_items SET available_at=0 WHERE batch=1")
    assert reprocessing.step(path)
    assert current(path) == [(1, 2, "unmatched")] and "건너뜀 1" in admin.get(url).text


def test_recovery_and_replay_storage_limit(admin, path, monkeypatch):
    from notification_collector.database import initialize
    from notification_collector.retention import total_size

    original(local(path), 1)
    activate(admin)
    url = queue(admin, numbers="1")
    with connect(path, write=True) as db:
        db.execute("UPDATE reprocess_items SET status='running',available_at=60,attempts=1")
        before = total_size(db)
    initialize(path)
    monkeypatch.setattr(reprocessing, "now", lambda: 59)
    assert not reprocessing.step(path)
    monkeypatch.setattr(reprocessing, "now", lambda: 60)
    assert reprocessing.step(path)
    with connect(path) as db:
        assert total_size(db) == before + len('{"number":"42"}')
    assert "시도 2회" in admin.get(url).text
    with connect(path, write=True) as db:
        db.execute("UPDATE retention SET capacity=?", (before + len('{"number":"42"}'),))
    queue(admin, numbers="1")
    assert reprocessing.step(path)
    assert current(path) == []


def test_changed_after_preview(admin, path):
    original(local(path), 1)
    activate(admin)
    _, args = compare(admin, numbers="1")
    activate(admin, rid=1, revision=1)
    assert admin.post("/rules/1/past/run", data=args).status_code == 409
    assert not reprocessing.step(path)
