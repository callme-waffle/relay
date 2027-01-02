import hashlib
import ipaddress
import secrets

from fastapi import Request
from fastapi.responses import PlainTextResponse, RedirectResponse

from .database import connect, now

COOKIE = "__Host-admin"
LIFETIME = 8 * 3600


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=3, maxmem=67108864)


def initialize_admin(path, password_file):
    with connect(path, write=True) as db:
        if db.execute("SELECT 1 FROM settings WHERE name='admin'").fetchone():
            return
        password = password_file.read_text().rstrip("\r\n")
        if len(password) < 16:
            raise ValueError("관리자 초기 암호는 16자 이상이어야 합니다.")
        salt = secrets.token_bytes(16)
        db.execute(
            "INSERT INTO settings VALUES ('admin', ?) ON CONFLICT(name) DO NOTHING",
            ((salt + derive(password, salt)).hex(),),
        )


def login(path, password):
    with connect(path) as db:
        record = bytes.fromhex(
            db.execute("SELECT value FROM settings WHERE name='admin'").fetchone()[0]
        )
    if not secrets.compare_digest(record[16:], derive(password, record[:16])):
        return None
    token = secrets.token_urlsafe()
    with connect(path, write=True) as db:
        db.execute("DELETE FROM sessions WHERE expires<=?", (now(),))
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?)",
            (digest(token), secrets.token_urlsafe(), now() + LIFETIME * 1000000),
        )
    return token


def restrict(app, networks):
    allowed = [ipaddress.ip_network(n.strip()) for n in networks.split(",")]

    @app.middleware("http")
    async def authorize(request: Request, call_next):
        try:
            peer = ipaddress.ip_address(request.client.host if request.client else "")
        except ValueError:
            return PlainTextResponse("접근 불가", 403)
        if not any(peer in n for n in allowed):
            return PlainTextResponse("접근 불가", 403)
        if request.url.path not in ("/login", "/static/style.css"):
            with connect(app.state.db) as db:
                row = db.execute(
                    "SELECT csrf FROM sessions WHERE digest=? AND expires>?",
                    (digest(request.cookies.get(COOKIE, "")), now()),
                ).fetchone()
            if not row:
                return RedirectResponse("/login", 303)
            request.state.csrf = row[0]
            if request.method not in ("GET", "HEAD"):
                if (
                    request.headers.get("content-type", "").split(";")[0]
                    != "application/x-www-form-urlencoded"
                ):
                    return PlainTextResponse("요청 형식 오류", 403)
                await request.body()
                csrf = (await request.form()).get("csrf", "")
                if not secrets.compare_digest(csrf.encode(), row[0].encode()):
                    return PlainTextResponse("요청 확인 실패", 403)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = (
            "default-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'"
        )
        response.headers["Referrer-Policy"] = "no-referrer"
        return response
