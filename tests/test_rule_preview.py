import socket

from test_rules import FORM

from notification_collector.database import connect


def test_preview_without_side_effects(admin, device, path, monkeypatch):
    device.post("/notifications", json={"delivery_id": "1", "title": "안내", "body": "번호 12345"})

    def snapshot():
        with connect(path) as db:
            return list(db.iterdump())

    def blocked(*args):
        raise AssertionError("external call")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    before = snapshot()
    form = dict(FORM, csrf=admin.csrf, recent_id="1", active="true", on_failure="forward")

    def preview(**changes):
        return admin.post("/rules/preview", data={**form, **changes})

    assert "12345" in preview().text
    assert "조건 불일치" in preview(pattern="다른 조건").text
    assert "필수 추출 항목" in preview(extract_pattern="(?P<number>없음)").text
    assert "문법" in preview(pattern="(").text
    assert preview(original_id="99").status_code == 404
    assert snapshot() == before
