from test_rules import FORM

from notification_collector.database import connect


def test_destination(admin, path):
    admin.post("/rules/save", data=dict(FORM, csrf=admin.csrf))

    def send(**kw):
        data = {
            "name": "east",
            "rid": 1,
            "url": "https://example.org/test",
            "method": "POST",
            "fields": "number",
            "csrf": admin.csrf,
        }
        return admin.post("/targets/save", data={**data, **kw})

    assert "가상 추출값" in send(preview=True).text
    assert send(originals="body").status_code == 400
    for url in ("http://example.org", "https://user:pwd@example.org", "https://example.org?a=b"):
        assert send(url=url).status_code == 400
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM delivery_targets").fetchone()[0] == 0
    assert send(originals="title", allow=True).status_code == 303
    assert "원본 title" in admin.get("/targets?edit=1").text
