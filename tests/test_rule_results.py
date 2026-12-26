import time

from conftest import apply, client
from test_processing import EXAMPLE, PAYLOAD, install

from notification_collector.main import create_app


def test_details_across_restart_and_cleanup(path, admin):
    rules = [dict(rule, name=rule["id"]) for rule in EXAMPLE["rules"]]
    device = install(path, rules)
    device.post("/notifications", json=PAYLOAD)
    url = "/notifications/1"
    assert "처리 대기" in admin.get(url).text
    with client(create_app(path, "ingest")):
        deadline = time.monotonic() + 5
        while "처리 완료" not in admin.get(url).text:
            assert time.monotonic() < deadline
            time.sleep(0.05)
    html = admin.get(url).text
    assert all(
        part in html
        for part in [
            "성공",
            "조건 불일치",
            "추출 실패",
            "필수 추출 항목",
            "orders · 버전 1",
            "tracking · 버전 1",
            "returns · 버전 1",
            "<dd>4821</dd>",
        ]
    )
    apply(admin, capacity=1)
    assert admin.get(url).status_code == 404
    assert device.post("/notifications", json=PAYLOAD).status_code == 410
