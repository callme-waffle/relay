"""Run only inside an isolated, ephemeral Relay release container."""

import http.client
import json
import os
import platform
import re
import ssl
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlencode


@contextmanager
def server(role, port):
    proc = subprocess.Popen(
        [sys.executable, "-m", "notification_collector", role],
        env={**os.environ, "LISTEN_HOST": "127.0.0.1", "PORT": str(port)},
    )
    try:
        for _ in range(150):
            if proc.poll() is not None:
                raise RuntimeError(f"{role} exited during startup")
            try:
                request("/login", port=port, expected=200 if role == "admin" else 404)
                break
            except ConnectionRefusedError:
                time.sleep(0.2)
        else:
            raise TimeoutError(role)
        yield
    finally:
        proc.terminate()
        proc.wait(timeout=30)


def request(path, data=None, expected=200, *, port=8443, cookie="", device=""):
    headers = {"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded"}
    body = urlencode(data) if data else None
    if device:
        headers = {"Authorization": device, "Content-Type": "application/json"}
        body = json.dumps(data)
    conn = http.client.HTTPSConnection(
        "127.0.0.1", port, context=ssl.create_default_context(cafile="/tls/cert.pem"), timeout=15
    )
    try:
        conn.request("POST" if data else "GET", path, body, headers)
        response = conn.getresponse()
        if response.status != expected:
            raise RuntimeError(f"{path} returned {response.status}, expected {expected}")
        return response.read().decode(), response.getheader("set-cookie", "").split(";")[0]
    finally:
        conn.close()


def query(key, version):
    messages = [
        {"method": "initialize", "params": {"protocolVersion": "2025-11-25"}},
        {"method": "tools/call", "params": {"name": "lookup", "arguments": {}}},
    ]
    out = subprocess.run(
        [sys.executable, "-m", "notification_collector.mcp_server"],
        env={**os.environ, "COLLECTOR_QUERY_KEY": key},
        input="".join(
            json.dumps(dict(msg, jsonrpc="2.0", id=i)) + "\n" for i, msg in enumerate(messages)
        ),
        capture_output=True,
        text=True,
        check=True,
        timeout=15,
    )
    init, response = [json.loads(line)["result"] for line in out.stdout.splitlines()]
    assert init["serverInfo"]["version"] == version
    return json.loads(response["content"][0]["text"])


def main(version, arch):
    assert __debug__ and os.getuid() == 10001
    assert platform.machine() == {"amd64": "x86_64", "arm64": "aarch64"}[arch]
    assert not (Path("/app/private").exists() or Path("/app/.env").exists())
    assert not Path(os.environ["COLLECTOR_DB"]).exists()
    password = Path("/run/secrets/admin_password").read_text().strip()
    sample = {"delivery_id": "one", "body": "배송 시작 · 주문번호 4821 · 오늘 도착 예정"}
    with server("admin", 8443), server("ingest", 8444):
        _, cookie = request("/login", {"password": password}, 303)
        home, _ = request("/", cookie=cookie)
        csrf = re.search('name="csrf" value="([^"]+)"', home)[1]

        def post(path, status=303, **fields):
            return request(path, dict(fields, csrf=csrf), status, cookie=cookie)[0]

        issued = post("/devices", 201, name="test")
        device = re.search("<pre>(Bearer [^<]+)", issued)[1]
        post(
            "/rules/save",
            name="order",
            field="body",
            pattern="배송",
            extract_field="body",
            extract_pattern=r"주문번호 (?P<number>\d+)",
            required="number",
            active=True,
            on_failure="record",
        )
        key = re.search("<pre>([^<]+)", post("/tools/keys", 200, name="test"))[1]
        post(
            "/tools/save",
            rid=1,
            name="lookup",
            description="test",
            grants=1,
            fields="number",
            active=True,
        )
        request("/notifications", sample, 201, port=8444, device=device)
        for _ in range(15):
            if query(key, version) == [{"number": "4821"}]:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("Missing order after ingestion")
    with server("ingest", 8444):
        text, _ = request("/notifications", sample, 200, port=8444, device=device)
        assert json.loads(text)["status"] == "duplicate"
        assert query(key, version) == [{"number": "4821"}]
    print(f"Verified {arch} {version}: login, receipt, extraction, query, restart, duplicate")


if __name__ == "__main__":
    main(*sys.argv[1:])
