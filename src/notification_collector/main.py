from pathlib import Path

from fastapi import FastAPI, Form, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from . import (
    auth,
    dashboard,
    delivery,
    delivery_targets,
    devices,
    ingestion,
    notifications,
    query_tools,
    reprocessing,
    retention,
    rules,
)
from .database import connect, initialize

ROOT = Path(__file__).parent


def create_app(path, role, *, networks="127.0.0.1/32,::1/128", password_file=None):
    initialize(path)
    app = FastAPI(openapi_url=None, lifespan=retention.lifespan)
    app.state.role = role
    app.state.db = path
    if role == "ingest":
        app.include_router(ingestion.router)
        return app
    if role != "admin":
        raise ValueError(role)
    auth.initialize_admin(path, password_file)
    auth.restrict(app, networks)
    pages = app.state.pages = Jinja2Templates(directory=ROOT / "templates")
    pages.env.filters["timestamp"] = devices.timestamp
    app.include_router(devices.router)
    app.include_router(notifications.router)
    app.include_router(retention.router)
    app.include_router(rules.router)
    app.include_router(query_tools.router)
    app.include_router(reprocessing.router)
    app.include_router(delivery.router)
    app.include_router(delivery_targets.router)
    app.mount("/static", StaticFiles(directory=ROOT / "static"))

    @app.get("/login")
    def sign_in(request: Request):
        return pages.TemplateResponse(request, "login.html")

    @app.post("/login")
    def check_password(request: Request, password: str = Form(...)):
        token = auth.login(path, password)
        if token is None:
            return pages.TemplateResponse(
                request, "login.html", {"error": "암호를 확인해 주세요."}, status_code=401
            )
        response = RedirectResponse("/", 303)
        response.set_cookie(
            auth.COOKIE, token, secure=True, httponly=True, samesite="strict", max_age=auth.LIFETIME
        )
        return response

    @app.post("/logout")
    def logout(request: Request):
        with connect(path, write=True) as db:
            db.execute(
                "DELETE FROM sessions WHERE digest=?", (auth.digest(request.cookies[auth.COOKIE]),)
            )
        response = RedirectResponse("/login", 303)
        response.delete_cookie(auth.COOKIE, secure=True)
        return response

    @app.get("/")
    def home(request: Request, period: str = "1h"):
        return pages.TemplateResponse(
            request,
            "home.html",
            {"dashboard": dashboard.overview(path, period), "labels": delivery.LABELS},
        )

    return app
