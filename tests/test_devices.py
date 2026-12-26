import re

from conftest import client

from notification_collector.database import connect


def test_issue_revoke(admin, ingest, path):
    result = admin.post("/devices", data={"csrf": admin.csrf, "name": "폰"})
    assert result.status_code == 201
    assert result.headers["cache-control"] == "no-store"
    token = re.search(r"<pre>Bearer ([^<]+)</pre>", result.text)[1]
    headers = {"Authorization": "Bearer " + token}
    assert client(admin.app).get("/devices", headers=headers).status_code == 303
    assert ingest.get("/devices", headers=headers).status_code == 404
    assert "수신 대기 중" in admin.get("/devices").text
    payload = {"delivery_id": "test-001", "body": "첫 연결 시험"}
    assert ingest.post("/notifications", headers=headers, json=payload).status_code == 201
    page = admin.get("/devices").text
    assert token not in page and "신규 저장" in page and "아직 없음" not in page
    assert ingest.post("/notifications", headers=headers, json=payload).status_code == 200
    assert "중복 확인" in admin.get("/devices").text
    assert admin.post("/devices/1/revoke", data={"csrf": admin.csrf}).status_code == 303
    assert "폐기됨" in admin.get("/devices").text
    assert (
        ingest.post(
            "/notifications", headers=headers, json=dict(payload, delivery_id="2")
        ).status_code
        == 401
    )
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 1
        assert db.execute("SELECT token_digest FROM devices").fetchone()[0] is None


def test_rejected_status_does_not_replace_last_success(admin, device, path):
    item = {"delivery_id": "sample", "body": "처음"}
    assert device.post("/notifications", json=item).status_code == 201
    with connect(path) as db:
        last = db.execute("SELECT last_received FROM devices").fetchone()[0]
    for payload, status, text in [
        (dict(item, body="두 번째"), 409, "전송 번호 충돌"),
        ({}, 422, "입력 형식 오류"),
    ]:
        assert device.post("/notifications", json=payload).status_code == status
        assert text in admin.get("/devices").text
        with connect(path) as db:
            assert db.execute("SELECT last_received FROM devices").fetchone()[0] == last
            assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 1
