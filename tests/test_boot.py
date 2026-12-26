import secrets

from conftest import client, csrf

from notification_collector.main import create_app


def test_boot_and_restart(tmp_path, path):
    password = tmp_path / "initial"
    first = secrets.token_hex()
    password.write_text(first)
    assert not path.exists()
    app = create_app(path, "admin", password_file=password, networks="127.0.0.1,192.0.2.0/28")
    c = client(app)
    assert c.get("/").headers["location"] == "/login"
    assert c.get("/static/style.css").status_code == 200
    assert c.post("/login", data={"password": "wrong"}).status_code == 401
    assert client(app, "192.0.2.14").get("/login").status_code == 200
    assert (
        client(app, "192.0.2.16")
        .get("/login", headers={"X-Forwarded-For": "127.0.0.1"})
        .status_code
        == 403
    )
    password.write_text(secrets.token_hex())
    c = client(create_app(path, "admin", password_file=password))
    assert c.post("/login", data={"password": first}).status_code == 303
    assert c.post("/logout", data={"csrf": "wrong"}).status_code == 403
    assert c.post("/logout", data={"csrf": csrf(c.get("/").text)}).status_code == 303
    assert c.get("/").status_code == 303


def test_ingest_has_no_console(ingest):
    assert ingest.get("/login").status_code == 404
    assert ingest.get("/openapi.json").status_code == 404
