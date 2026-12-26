import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .auth import digest
from .database import connect, now

router = APIRouter()


def timestamp(us):
    if us is None:
        return "아직 없음"
    return datetime.fromtimestamp(us / 1000000, tz=UTC).strftime("%Y-%m-%d %H:%M:%S UTC")


@router.get("/devices")
def devices(request: Request):
    return device_list(request)


def device_list(request, error=None):
    with connect(request.app.state.db) as db:
        items = db.execute(
            "SELECT id,name,created_at,revoked_at,last_received,last_status FROM devices ORDER BY id DESC"
        ).fetchall()
    return request.app.state.pages.TemplateResponse(
        request, "devices.html", {"items": items, "error": error}
    )


@router.post("/devices")
def issue(request: Request, name: str = Form("")):
    name = name.strip()
    if not name:
        return device_list(request, "기기 이름을 입력해 주세요.")
    token = secrets.token_urlsafe(32)
    with connect(request.app.state.db, write=True) as db:
        device_id = db.execute(
            "INSERT INTO devices(name,token_digest,created_at) VALUES(?,?,?)",
            (name, digest(token), now()),
        ).lastrowid
    return request.app.state.pages.TemplateResponse(
        request, "issued.html", {"name": name, "token": token, "id": device_id}, status_code=201
    )


@router.post("/devices/{device_id}/revoke")
def revoke(request: Request, device_id: int):
    with connect(request.app.state.db, write=True) as db:
        changed = db.execute(
            "UPDATE devices SET token_digest=NULL,revoked_at=? WHERE id=? AND revoked_at IS NULL",
            (now(), device_id),
        )
        if not changed.rowcount:
            raise HTTPException(404, "사용 중인 기기가 없습니다.")
    return RedirectResponse("/devices", 303)
