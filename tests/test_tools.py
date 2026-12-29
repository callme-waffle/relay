import re

from test_rules import FORM

from notification_collector.database import connect


def setup_tools(admin):
    def send(path, **args):
        return admin.post(path, data=dict(csrf=admin.csrf, **args))

    send(
        "/rules/save", **dict(FORM, active=True, extract_pattern=r"(?P<kind>번호) (?P<number>\d+)")
    )
    html = send("/tools/keys", name="시험").text
    key = re.search("<pre>([^<]+)</pre>", html)[1]
    for name, field in [("lookup", "number"), ("summary", "kind")]:
        assert (
            send(
                "/tools/save",
                rid=1,
                name=name,
                description="시험",
                fields=field,
                grants=[1],
                active=True,
            ).status_code
            == 303
        )
    return key


def test_tools(admin, path):
    key = setup_tools(admin)
    html = admin.get("/tools?edit=1").text
    assert "lookup" in html and "summary" in html and key not in html
    assert (
        admin.post(
            "/tools/save",
            data={
                "csrf": admin.csrf,
                "rid": 1,
                "name": "bad",
                "description": "x",
                "fields": "body",
            },
        ).status_code
        == 400
    )
    with connect(path) as db:
        assert db.execute("SELECT count(*) FROM tool_permissions").fetchone()[0] == 2
        assert db.execute("SELECT digest FROM query_credentials").fetchone()[0] != key
