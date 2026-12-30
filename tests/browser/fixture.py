"""Serve Playwright's intercepted requests through TestClient without listening on a port."""

import json
import secrets
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from conftest import client, csrf
from test_rules import FORM

from notification_collector.database import connect, now
from notification_collector.main import create_app


def seed(admin, path):
    token = csrf(admin.get("/").text)
    for name in ("예약 확인", "주문 기록", "일정 알림", "배송 조회"):
        response = admin.post("/rules/save", data=dict(FORM, name=name, active=True, csrf=token))
        assert response.status_code == 303
    instant = now()
    with connect(path, write=True) as db:
        db.execute("INSERT INTO devices(id,name,created_at) VALUES(1,'시험 기기',?)", (instant,))
        for i, name in enumerate(("개인 비서", "일정 관리", "기록 도우미", "테스트"), 1):
            db.execute("INSERT INTO query_credentials VALUES(?,?,?,?)", (i, name, str(i), instant))
            db.execute(
                """INSERT INTO query_tools VALUES(?,? ,?,'시험','["number"]','','',30,50,1,1)""",
                (i, i, f"lookup_{i}"),
            )
            if i < 4:
                db.execute("INSERT INTO tool_permissions VALUES(?,?)", (i, i))
            db.execute(
                """INSERT INTO delivery_targets VALUES(?,?,?,'["number"]',
                'https://example.invalid/test','POST','','[]',1,1)""",
                (i, i, ("개인 달력", "주문 보관함", "일정 목록", "배송 기록")[i - 1]),
            )
        for n in range(1, 601):
            i = (n - 1) % 4 + 1
            payload = json.dumps(
                {
                    "app": ("예약", "마켓", "일정", "택배")[i - 1],
                    "title": "안내",
                    "body": "번호 12345" if n != 1 else "긴원문" * 650,
                },
                ensure_ascii=False,
            )
            at = instant - (600 - n) * 6_000_000
            status = "failed" if n % 29 == 0 or n in (340, 341, 599) else "success"
            db.execute(
                "INSERT INTO notifications VALUES(?,1,?,?,?,?)",
                (n, str(n), payload, len(payload.encode()), at),
            )
            db.execute(
                "INSERT INTO jobs(notification_id,source,rule_versions,status) VALUES(?,'new',?,'completed')",
                (n, json.dumps([[i, 1]])),
            )
            db.execute(
                "INSERT INTO rule_runs VALUES(?,?,?,1,'new','success',NULL,NULL,?)", (n, n, i, at)
            )
            db.execute(
                "INSERT INTO delivery_jobs VALUES(?,?,?,1,?,?,?,1,?)", (n, n, i, i, n, status, at)
            )
            db.execute(
                "INSERT INTO delivery_attempts VALUES(?,1,?,?,?)",
                (n, at, status, 200 if status == "success" else 503),
            )
        db.execute("""INSERT INTO receipt_log(device_id,received_at,code,notification_id)
                      SELECT device_id,stored_at,201,id FROM notifications""")
        db.execute(
            "INSERT INTO receipt_log(device_id,received_at,code) VALUES(1,?,422)", (instant + 1,)
        )
        db.execute("UPDATE activations SET boundary=600")


def run(folder):
    path = folder / "sample.sqlite"
    password = folder / "password"
    password.write_text(secrets.token_hex())
    # No lifespan workers. No outbound services or production credentials.
    admin = client(create_app(path, "admin", password_file=password))
    print(json.dumps(password.read_text()), flush=True)
    for line in sys.stdin:
        request = json.loads(line)
        if request == "seed":
            seed(admin, path)
            print("true", flush=True)
            continue
        response = admin.request(**request)
        headers = {
            k: v
            for k, v in response.headers.items()
            if k in ("content-type", "location", "content-security-policy")
        }
        print(
            json.dumps({"status": response.status_code, "headers": headers, "body": response.text}),
            flush=True,
        )


if __name__ == "__main__":
    with TemporaryDirectory() as temp:
        run(Path(temp))
