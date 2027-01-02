import re
import secrets

import pytest
from fastapi.testclient import TestClient

from notification_collector.auth import digest
from notification_collector.database import connect, now
from notification_collector.main import create_app


@pytest.fixture
def path(tmp_path, request):
    if getattr(request, "param", None) == "postgres":
        return request.getfixturevalue("pg_url")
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


@pytest.fixture
def pg_url():
    """Each test owns one disposable schema in the dedicated loopback database."""
    import os
    from urllib.parse import urlsplit

    import psycopg
    from psycopg import sql

    url = os.getenv("RELAY_TEST_POSTGRES")
    if not url:
        pytest.skip("Set RELAY_TEST_POSTGRES to run the PostgreSQL process tests")
    parts = urlsplit(url)
    if (
        parts.scheme != "postgresql"
        or parts.hostname != "127.0.0.1"
        or parts.path != "/relay_m6"
        or parts.query
        or parts.fragment
        or parts.username != "relay_m6"
    ):
        pytest.fail("Use a dedicated local relay_m6 test database")
    schema = "m6_" + secrets.token_hex(10)
    with psycopg.connect(url, autocommit=True) as db:
        db.execute(sql.SQL("CREATE SCHEMA {}").format(sql.Identifier(schema)))
        try:
            yield url + "?options=-csearch_path%3D" + schema
        finally:
            db.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(sql.Identifier(schema)))
