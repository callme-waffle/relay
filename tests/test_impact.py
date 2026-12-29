import re

from test_rules import FORM

from notification_collector.database import connect


def ticket(page):
    return re.search('name="ticket" value="([^"]+)"', page.text)[1]


def test_review_and_activation(admin, path):
    form = dict(FORM, csrf=admin.csrf, active=True)
    page = admin.post("/rules/save", data=dict(form, review=True))
    assert "변경 취소" in page.text and "아직 규칙이 없습니다" in admin.get("/rules").text
    saved = admin.post("/rules/save", data=dict(form, ticket=ticket(page)))
    assert "기존 알림에도" in admin.get(saved.headers["location"]).text
    assert "기존 알림에도" not in admin.get("/rules").text
    with connect(path, write=True) as db:
        assert db.execute("SELECT active FROM rules").fetchone()[0] == 1
        db.execute(
            """INSERT INTO query_tools VALUES(1,1,'lookup','d','["number"]','','',30,50,1,1)"""
        )
        db.execute(
            """INSERT INTO delivery_targets VALUES(1,1,'receiver','["number"]','https://example.org','POST','','[]',1,1)"""
        )
    edit = dict(form, rid=1, revision=1, extract_pattern="(?P<other>.+)", required="")
    page = admin.post("/rules/save", data=edit)
    assert all(x in page.text for x in ("lookup", "receiver", "누락 항목", "number"))
    assert (
        admin.post("/rules/save", data=dict(edit, ticket=ticket(page), name="changed")).status_code
        == 409
    )
    assert admin.post("/rules/save", data=dict(edit, ticket=ticket(page))).status_code == 303
    with connect(path) as db:
        assert not db.execute("SELECT active FROM query_tools").fetchone()[0]
        assert not db.execute("SELECT active FROM delivery_targets").fetchone()[0]


def test_original_warning_and_changed_link(admin):
    from test_delivery import target

    admin.post("/rules/save", data=dict(FORM, csrf=admin.csrf, active=True))
    target(admin, allow=True, originals="body")
    change = dict(FORM, csrf=admin.csrf, active=True, rid=1, revision=1, on_failure="forward")
    page = admin.post("/rules/save", data=change)
    assert "원본 허용 항목 · body" in page.text
    target(admin, "west")
    assert admin.post("/rules/save", data=dict(change, ticket=ticket(page))).status_code == 409
