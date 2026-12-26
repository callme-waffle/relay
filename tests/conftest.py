import re
import secrets

import pytest
from fastapi.testclient import TestClient

from notification_collector.main import create_app


@pytest.fixture
def path(tmp_path):
    return tmp_path / "test.sqlite"


def client(app, peer="127.0.0.1"):
    return TestClient(
        app, base_url="https://testserver", client=(peer, 3000), follow_redirects=False
    )


def csrf(text):
    return re.search(r'name="csrf" value="([^"]+)"', text)[1]


@pytest.fixture
def admin(path, tmp_path):
    password = tmp_path / "password"
    password.write_text(secrets.token_hex())
    with client(create_app(path, "admin", password_file=password)) as c:
        assert c.post("/login", data={"password": password.read_text()}).status_code == 303
        c.csrf = csrf(c.get("/").text)
        yield c


@pytest.fixture
def ingest(path):
    with client(create_app(path, "ingest")) as c:
        yield c
