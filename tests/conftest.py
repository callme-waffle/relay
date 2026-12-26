import re
import secrets

import pytest
from fastapi.testclient import TestClient

from notification_collector.auth import digest
from notification_collector.database import connect, now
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


def register(path):
    token = secrets.token_urlsafe()
    with connect(path, write=True) as db:
        db.execute(
            "INSERT INTO devices(name,token_digest,created_at) VALUES('가상 기기',?,?)",
            (digest(token), now()),
        )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def device(ingest, path):
    ingest.headers.update(register(path))
    return ingest


def preview(admin, **limits):
    page = admin.post("/retention/preview", data={"csrf": admin.csrf, **limits})
    assert page.status_code == 200
    token = re.search(r'name="token" value="([^"]+)"', page.text)[1]
    return page.text, {"csrf": admin.csrf, "token": token}


def apply(admin, **limits):
    _, data = preview(admin, **limits)
    assert admin.post("/retention/apply", data=data).status_code == 303
