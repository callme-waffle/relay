import re

import pytest
from conftest import apply, client, register

from notification_collector.database import RECEIPT_TTL, connect, initialize, now
from notification_collector.retention import cleanup

URL = "/devices/1/receipts"


def test_receipts_filter_and_device_privacy(admin, device, path):
    item = {"app": "<첫번째>", "body": "본문 비공개"}
    saved = device.post("/notifications", json=item).json()
    retry = {**item, "delivery_id": saved["delivery_id"]}
    assert device.post("/notifications", json=retry).status_code == 200
    assert device.post("/notifications", json=dict(retry, body="다른 내용")).status_code == 409
    assert device.post("/notifications", content=b"wrong").status_code == 415
    assert device.post("/notifications", json={}).status_code == 422
    assert (
        device.post(
            "/notifications", json=item, headers={"Authorization": "Bearer invalid"}
        ).status_code
        == 401
    )
    assert (
        device.post("/notifications", headers=register(path), json={"app": "다른 기기"}).status_code
        == 201
    )
    assert client(admin.app).get(URL).status_code == 303
    assert device.get(URL).status_code == 404
    assert admin.get("/devices/999/receipts").status_code == 404
    assert admin.get(URL + "?page=0").status_code == 422
    page = admin.get("/devices").text
    assert URL in page and "최근 30일 5건" in page
    history = admin.get(URL).text
    assert "전체 5건" in history and "오류 3건" in history
    assert "다른 기기" not in history and "&lt;첫번째&gt;" in history
    assert "/notifications/1" in history and "/notifications/2" not in history
    assert "본문 비공개" not in history and saved["delivery_id"] not in history
    assert device.headers["authorization"].split()[1] not in history
    assert re.findall(r"· (\d{3})</span>", history) == ["422", "415", "409", "200", "201"]
    errors = admin.get(URL + "?errors=1").text
    assert "신규 저장" not in errors and "중복 확인" not in errors and "전송 번호 충돌" in errors
    with connect(path) as db:
        assert {c["name"] for c in db.execute("pragma table_info(receipt_log)")} == {
            "id",
            "device_id",
            "received_at",
            "code",
            "notification_id",
        }
    assert admin.post("/devices/1/revoke", data={"csrf": admin.csrf}).status_code == 303
    assert device.post("/notifications", json=item).status_code == 401
    assert "전체 5건" in admin.get(URL).text


def test_history_age_and_deleted_original(admin, device, path, monkeypatch):
    payload = {"body": "가상 알림", "delivery_id": "old"}
    assert device.post("/notifications", json=payload).status_code == 201
    apply(admin, capacity=1)
    assert device.post("/notifications", json=payload).status_code == 410
    html = admin.get(URL).text
    assert "삭제한 전송 차단" in html and "원본 삭제됨" in html and "/notifications/1" not in html
    with connect(path) as db:
        assert db.execute("SELECT count(notification_id) FROM receipt_log").fetchone()[0] == 0
        cutoff = db.execute("SELECT max(received_at) FROM receipt_log").fetchone()[0] + RECEIPT_TTL
    monkeypatch.setattr("notification_collector.devices.now", lambda: cutoff)
    assert "전체 0건" in admin.get(URL).text
    monkeypatch.setattr("notification_collector.retention.now", lambda: cutoff)
    cleanup(path)
    with connect(path) as db:
        assert not db.execute("SELECT 1 FROM receipt_log").fetchone()


def test_legacy_receipts_migrate_once(admin, device, path):
    for i in range(2):
        assert device.post("/notifications", json={"app": f"기존앱{i}"}).status_code == 201
    with connect(path, write=True) as db:
        db.execute("UPDATE notifications SET stored_at=? WHERE id=1", (now() - RECEIPT_TTL,))
        db.execute("DROP TABLE receipt_log")
    initialize(path)
    initialize(path)
    html = admin.get(URL).text
    assert (
        "기존 원본" in html and "기존앱1" in html and "기존앱0" not in html and "전체 1건" in html
    )
    assert device.post("/notifications", json={"app": "새앱"}).status_code == 201
    initialize(path)
    with connect(path) as db:
        assert [
            tuple(r) for r in db.execute("SELECT notification_id,code FROM receipt_log ORDER BY id")
        ] == [(2, None), (3, 201)]


def test_pagination_stable_for_equal_times(admin, device, monkeypatch):
    t = now()
    monkeypatch.setattr("notification_collector.ingestion.now", lambda: t)
    assert "아직 이 기기의 수신 기록이 없습니다" in admin.get(URL).text
    for i in range(31):
        assert device.post("/notifications", json={"app": f"앱-{i:02d}"}).status_code == 201
    first = admin.get(URL).text
    second = admin.get(URL + "?page=2").text
    assert "다음 →" in first and "앱-30" in first and "앱-00" not in first
    assert "← 이전" in second and "앱-00" in second and "앱-30" not in second


def test_log_rollback(device, path):
    import sqlite3

    with connect(path, write=True) as db:
        db.execute(
            "CREATE TRIGGER stop_log BEFORE INSERT ON receipt_log BEGIN SELECT RAISE(ABORT,'test'); END"
        )
    with pytest.raises(sqlite3.IntegrityError):
        device.post("/notifications", json={"body": "취소"})
    with connect(path) as db:
        assert not db.execute("SELECT * FROM notifications").fetchall()
        assert not db.execute("SELECT * FROM jobs").fetchall()
        assert db.execute("SELECT last_status FROM devices").fetchone()[0] is None
