import json
from pathlib import Path

from notification_collector.notifications import midnight


def test_search_and_detail(admin, device, monkeypatch):
    shown = json.loads((Path(__file__).parent / "fixtures/m1/device-sanitized.json").read_text())[
        "displayed"
    ]
    a = {
        "delivery_id": "a",
        "app": shown["App"],
        "title": shown["Title"],
        "body": shown["Body"],
        "date_text": shown["Date"],
        "subtitle": "",
        "sender": None,
    }
    b = {
        "delivery_id": "b",
        "app": "다른 앱",
        "body": "<script>50%_</script>",
        "received_at": "2020-03-01T01:02:03+09:00",
    }
    for day, payload in [("2026-01-02", a), ("2026-01-03", b)]:
        monkeypatch.setattr("notification_collector.ingestion.now", lambda day=day: midnight(day))
        assert device.post("/notifications", json=payload).status_code == 201

    def result(**params):
        return admin.get("/notifications", params=params).text

    assert "검색 결과 2건" in result()
    assert "검색 결과 1건" in result(app=a["app"], q="입금", start="2026-01-02", end="2026-01-02")
    assert "검색 결과 0건" in result(app=a["app"], q="%")
    assert "검색 결과 1건" in result(q="%_")
    assert "검색 결과 1건" in result(start="2026-01-03")
    assert "검색 결과 0건" in result(end="2026-01-01")
    assert admin.get("/notifications?start=invalid").status_code == 400
    first = admin.get("/notifications/1").text
    assert all(k in first for k in ("미제공", "값 없음 (null)", "빈 문자열", a["date_text"]))
    second = admin.get("/notifications/2").text
    assert b["received_at"] in second and "2026-01-03 00:00:00 UTC" in second
    assert "<script>" not in second and "&lt;script&gt;" in second
