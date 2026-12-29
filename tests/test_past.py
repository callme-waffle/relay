import re

from test_rules import FORM

from notification_collector.database import connect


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
