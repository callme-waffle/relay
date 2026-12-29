"""Two local TLS receivers. Only socket routing is replaced, never delivery logic."""

import json
import re
import socket
import ssl
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from test_delivery import target
from test_ingestion import cases
from test_mcp import call
from test_past import activate, local, original, queue
from test_processing import install
from test_rules import FORM

from notification_collector import delivery, processing, reprocessing
from notification_collector.database import connect


class Receiver(BaseHTTPRequestHandler):
    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.server.received.append((self.path, data, self.headers.get("Authorization")))
        self.send_response(self.server.status)
        self.end_headers()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def servers(tmp_path_factory):
    folder = tmp_path_factory.mktemp("local_tls")
    cert, key = folder / "cert.pem", folder / "key.pem"
    subprocess.run(
        [
            "openssl",
            "req",
            "-x509",
            "-newkey",
            "rsa:2048",
            "-days",
            "1",
            "-nodes",
            "-subj",
            "/CN=localhost",
            "-addext",
            "subjectAltName=DNS:localhost",
            "-keyout",
            str(key),
            "-out",
            str(cert),
        ],
        check=True,
        capture_output=True,
    )
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(cert, key)
    pair = []
    try:
        for _ in range(2):
            server = HTTPServer(("127.0.0.1", 0), Receiver)
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
            threading.Thread(target=server.serve_forever, daemon=True).start()
            pair.append(server)
        yield pair, cert
    finally:
        for server in pair:
            server.shutdown()
            server.server_close()


@pytest.fixture
def receivers(servers, monkeypatch):
    pair, cert = servers
    monkeypatch.setenv("SSL_CERT_FILE", str(cert))
    for s in pair:
        s.received = []
        s.status = 200

    def route(host, port):
        assert host == "localhost" and port in [s.server_port for s in pair]
        return socket.create_connection(("127.0.0.1", port), timeout=5)

    monkeypatch.setattr(delivery, "dial", route)
    return pair


def address(s, name):
    return f"https://localhost:{s.server_port}/{name}"


@pytest.mark.parametrize("case", cases, ids=lambda c: c["id"])
def test_m1_outputs(case, admin, path, receivers):
    device = install(path, case["rules"])
    ids = {rule["id"]: i for i, rule in enumerate(case["rules"], 1)}
    resp = admin.post("/tools/keys", data={"csrf": admin.csrf, "name": "local"})
    key = re.search("<pre>([^<]+)", resp.text)[1]
    for t in case["tools"]:
        assert (
            admin.post(
                "/tools/save",
                data={
                    "csrf": admin.csrf,
                    "rid": ids[t["rule"]],
                    "name": t["id"],
                    "description": "test",
                    "fields": ",".join(t["fields"]),
                    "grants": [1],
                    "active": True,
                },
            ).status_code
            == 303
        )
    for i, t in enumerate(case["targets"]):
        target(
            admin,
            t["id"],
            rid=ids[t["rule"]],
            url=address(receivers[i % 2], t["id"]),
            fields=",".join(t["fields"]),
        )
    for r in case["requests"]:
        assert device.post("/notifications", json=r["input"]).status_code in (200, 201)
        processing.step(path)
    while delivery.step(path):
        pass
    expected = case["expected"]
    assert {t["id"]: call(path, key, t["id"]) for t in case["tools"]} == expected["queries"]
    for i, t in enumerate(case["targets"]):
        values = [v for p, v, _ in receivers[i % 2].received if p == "/" + t["id"]]
        assert len(values) == expected["send_counts"][t["id"]]
        assert values == [
            {k: r["values"][k] for k in t["fields"]}
            for r in expected["runs"]
            if r["status"] == "success" and r["rule"] == t["rule"]
        ]


def test_failure_and_no_replay(admin, path, receivers):
    c = local(path)
    activate(admin)
    receivers[0].status = 503
    for i, s in enumerate(receivers):
        target(admin, str(i), url=address(s, "receive"))
    original(c, 1)
    assert processing.step(path)
    assert delivery.step(path) and delivery.step(path)
    with connect(path) as db:
        assert [r[0] for r in db.execute("SELECT status FROM delivery_jobs ORDER BY id")] == [
            "failed",
            "success",
        ]
    assert (
        admin.post("/rules/preview", data=dict(FORM, csrf=admin.csrf, recent_id="1")).status_code
        == 200
    )
    edit = dict(FORM, csrf=admin.csrf, rid=1, revision=1, active=True)
    review = admin.post("/rules/save", data=edit)
    token = re.search('name="ticket" value="([^"]+)"', review.text)[1]
    assert admin.post("/rules/save", data=dict(edit, ticket=token)).status_code == 303
    queue(admin, 2, "1")
    assert reprocessing.step(path)
    assert not delivery.step(path)
    assert [len(s.received) for s in receivers] == [1, 1]


def test_only_allowed_original(admin, path, receivers, tmp_path, monkeypatch):
    c = local(path)
    activate(admin, on_failure="forward")
    (tmp_path / "test_secret").write_text("synthetic")
    monkeypatch.setenv("DELIVERY_SECRETS", str(tmp_path))
    target(
        admin,
        "east",
        url=address(receivers[0], "east"),
        allow=True,
        originals="title",
        secret="test_secret",
    )
    target(admin, "west", url=address(receivers[1], "west"))
    original(c, 1, "private")
    assert processing.step(path)
    assert delivery.step(path) and not delivery.step(path)
    assert receivers[0].received == [("/east", {"title": "안내"}, "Bearer synthetic")]
    assert not receivers[1].received
    assert "synthetic" not in admin.get("/deliveries").text
