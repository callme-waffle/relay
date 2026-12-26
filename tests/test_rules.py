import sqlite3

import pytest
from conftest import client

from notification_collector.database import connect, initialize

FORM = {
    "name": "첫 규칙",
    "field": "title",
    "pattern": "안내",
    "extract_field": "body",
    "extract_pattern": r"번호 (?P<number>\d+)",
    "required": "number",
    "on_failure": "record",
}


def test_rule_admin(admin, ingest, path):
    assert client(admin.app).get("/rules").status_code == 303
    assert ingest.get("/rules").status_code == 404
    assert admin.post("/rules/save", data=FORM).status_code == 403
    assert admin.get("/rules/new").status_code == 200
    form = dict(FORM, csrf=admin.csrf)
    for change in [
        {"required": "missing"},
        {"pattern": "("},
        {"on_failure": "other"},
        {"field": "delivery_id"},
    ]:
        assert admin.post("/rules/save", data={**form, **change}).status_code == 400
    assert admin.post("/rules/save", data=form).status_code == 303
    assert "비활성" in admin.get("/rules").text
    assert "첫 규칙" in admin.get("/rules/1/edit").text
    assert (
        admin.post("/rules/1/toggle", data={"csrf": admin.csrf, "revision": 1}).status_code == 303
    )
    new = dict(form, rid=1, revision=1, name="<b>두 번째</b>", active="true")
    assert admin.post("/rules/save", data=new).status_code == 409
    assert admin.post("/rules/save", data=dict(new, revision=2)).status_code == 303
    initialize(path)
    versions = admin.get("/rules/1/versions").text
    assert "첫 규칙" in versions and "&lt;b&gt;두 번째" in versions
    with connect(path) as db:
        assert tuple(db.execute("SELECT version,active FROM rules").fetchone()) == (2, 1)
        for query in ("UPDATE rule_versions SET version=3", "DELETE FROM rule_versions"):
            with pytest.raises(sqlite3.IntegrityError):
                db.execute(query)
