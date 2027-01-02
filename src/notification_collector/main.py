import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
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


@asynccontextmanager
async def lifespan(app):
    if app.state.role == "ingest":
        from .worker import background

        async with background(app.state.db):
            yield
    else:
        if app.state.role == "admin":
            await asyncio.to_thread(retention.cleanup, app.state.db)
        yield


def create_app(path, role, *, networks="127.0.0.1/32,::1/128", password_file=None):
    initialize(path)
    app = FastAPI(openapi_url=None, lifespan=lifespan)
    app.state.role = role
    app.state.db = path
    if role in ("ingest", "ingest-only"):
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

    @app.exception_handler(HTTPException)
    @app.exception_handler(RequestValidationError)
    async def console_error(request: Request, exc: HTTPException | RequestValidationError):
        invalid = isinstance(exc, RequestValidationError)
        if "text/html" not in request.headers.get("accept", ""):
            handler = request_validation_exception_handler if invalid else http_exception_handler
            return await handler(request, exc)
        status = 422 if invalid else exc.status_code
        detail = "입력 항목과 형식을 확인해 주세요." if invalid else exc.detail
        if detail in ("Not Found", "Bad Request"):
            detail = (
                "요청한 항목을 찾을 수 없습니다." if status == 404 else "입력값을 확인해 주세요."
            )
        return pages.TemplateResponse(request, "error.html", {"error": detail}, status_code=status)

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
