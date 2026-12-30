import pytest
from conftest import client
from test_delivery import target
from test_past import activate
from test_tools import setup_tools

from notification_collector import dashboard
from notification_collector.database import connect, now


def test_empty_dashboard_is_private(admin, ingest):
    assert client(admin.app).get("/").status_code == 303
    assert ingest.get("/").status_code == 404
    assert client(admin.app).get("/static/chart.js").status_code == 303
    page = admin.get("/?period=bad")
    assert "확정된 전송 0건" in page.text and "등록된 조회 키가 없습니다" in page.text
    assert "data-series=" not in page.text and "시뮬레이션" not in page.text
    assert 'href="/?period=1h" aria-current="true"' in page.text
    assert "default-src 'self'" in page.headers["content-security-policy"]


def test_apps_count_only_nonempty_names_and_do_not_leak_body(admin, device, path):
    for i, app in enumerate(["가상", "가상", "", None, "별도"]):
        response = device.post(
            "/notifications", json={"app": app, "body": "비공개 본문", "delivery_id": str(i)}
        )
        assert response.status_code == 201
    data = dashboard.overview(path, "1h")
    assert (data["apps"], data["stored"]) == (2, 5)
    assert "비공개 본문" not in admin.get("/").text


def test_permission_count_tracks_active_tools_and_revocation(admin, path):
    key = setup_tools(admin)
    page = admin.get("/").text
    assert "도구 2개 사용 가능" in page and key not in page
    assert dashboard.overview(path, "1h")["allowed"] == 1
    with connect(path, write=True) as db:
        db.execute("UPDATE query_tools SET active=0")
    assert dashboard.overview(path, "1h")["allowed"] == 0
    assert admin.post("/tools/keys/1/revoke", data={"csrf": admin.csrf}).status_code == 303
    assert not dashboard.overview(path, "1h")["platforms"]


@pytest.mark.parametrize(
    ("period", "seconds", "length"), [("1h", 3600, 60), ("24h", 86400, 24), ("7d", 604800, 7)]
)
def test_rate_excludes_unconfirmed_and_start_boundary(
    admin, device, path, period, seconds, length, monkeypatch
):
    activate(admin)
    target(admin)
    response = device.post(
        "/notifications", json={"app": "<b>앱</b>", "body": "비공개 본문", "delivery_id": "1"}
    )
    assert response.status_code == 201
    end = now()
    start = end - seconds * 1_000_000
    monkeypatch.setattr(dashboard, "now", lambda: end)
    with connect(path, write=True) as db:
        for attempt, (at, status) in enumerate(
            [
                (start, "failed"),
                (start + 1, "failed"),
                (end, "success"),
                (end, "sending"),
                (end, "uncertain"),
                (end, "skipped"),
                (end + 1, "failed"),
            ],
            1,
        ):
            db.execute("INSERT INTO delivery_attempts VALUES(1,?,?,?,NULL)", (attempt, at, status))
    chart = dashboard.overview(path, period)["chart"]
    assert len(chart["buckets"]) == len(chart["labels"]) == length
    assert chart["buckets"][0] == [1, 1] and chart["buckets"][-1] == [1, 0]
    assert (chart["total"], chart["failed"]) == (2, 1)
    page = admin.get("/?period=" + period).text
    assert "50.00%" in page and "&lt;b&gt;앱&lt;/b&gt;" in page
    assert "비공개 본문" not in page and "invalid/test" not in page


def test_browser_error_does_not_echo_form_or_change_machine_response(admin):
    headers = {"accept": "text/html"}
    page = admin.get("/notifications/999", headers=headers)
    assert (
        page.status_code == 404
        and 'role="alert"' in page.text
        and "원본을 찾을 수 없습니다" in page.text
    )
    assert admin.get("/notifications/999").json()["detail"] == "원본을 찾을 수 없습니다."
    invalid = admin.post(
        "/tools/save", data={"csrf": admin.csrf, "rid": "never-echo-this"}, headers=headers
    )
    assert invalid.status_code == 422 and "never-echo-this" not in invalid.text


def test_links_from_rules_use_only_names_and_edit_ids(admin):
    setup_tools(admin)
    target(admin)
    for url in ("/rules", "/rules/1/edit"):
        page = admin.get(url).text
        assert 'href="/tools?edit=1#editor"' in page and 'href="/targets?edit=1#editor"' in page
        assert "east.invalid" not in page
