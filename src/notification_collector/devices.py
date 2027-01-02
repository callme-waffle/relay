import secrets
from datetime import UTC, datetime

from fastapi import APIRouter, Form, HTTPException, Query, Request
from fastapi.responses import RedirectResponse

from .auth import digest
from .database import RECEIPT_TTL, connect, now

router = APIRouter()
PAGE_SIZE = 30
RECEIPT_LABELS = {
    None: "기존 원본",
    201: "신규 저장",
    200: "중복 확인",
    409: "전송 번호 충돌",
    410: "삭제한 전송 차단",
    415: "요청 형식 오류",
    422: "입력 항목 오류",
}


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
            """SELECT d.id,d.name,d.created_at,d.revoked_at,d.last_received,d.last_status,
                 (SELECT count(*) FROM receipt_log l WHERE l.device_id=d.id AND l.received_at>?) AS receipts
               FROM devices d ORDER BY d.id DESC""",
            (now() - RECEIPT_TTL,),
        ).fetchall()
    return request.app.state.pages.TemplateResponse(
        request, "devices.html", {"items": items, "error": error}
    )


@router.get("/devices/{device_id}/receipts")
def receipts(
    request: Request,
    device_id: int,
    page: int = Query(1, ge=1, le=2**31),
    errors: bool = False,
):
    with connect(request.app.state.db) as db:
        device = db.execute(
            "SELECT id,name,revoked_at FROM devices WHERE id=?", (device_id,)
        ).fetchone()
        if not device:
            raise HTTPException(404, "기기를 찾을 수 없습니다.")
        params = (device_id, now() - RECEIPT_TTL)
        total, failed = db.execute(
            """SELECT count(*),count(*) FILTER(WHERE code>=400) FROM receipt_log
               WHERE device_id=? AND received_at>?""",
            params,
        ).fetchone()
        rows = db.execute(
            """SELECT l.received_at,l.code,n.id AS original,
                      json_extract(n.payload,'$.app') AS app
               FROM receipt_log l LEFT JOIN notifications n
                    ON n.id=l.notification_id AND n.device_id=l.device_id
               WHERE l.device_id=? AND l.received_at>? AND (NOT ? OR l.code>=400)
               ORDER BY l.received_at DESC,l.id DESC LIMIT ? OFFSET ?""",
            (*params, errors, PAGE_SIZE, (page - 1) * PAGE_SIZE),
        ).fetchall()
    return request.app.state.pages.TemplateResponse(
        request,
        "receipts.html",
        {
            "device": device,
            "items": rows,
            "labels": RECEIPT_LABELS,
            "total": total,
            "failed": failed,
            "page": page,
            "errors": errors,
            "more": page * PAGE_SIZE < (failed if errors else total),
        },
    )


@router.post("/devices")
def issue(request: Request, name: str = Form("")):
    name = name.strip()
    if not name:
        return device_list(request, "기기 이름을 입력해 주세요.")
    token = secrets.token_urlsafe(32)
    with connect(request.app.state.db, write=True) as db:
        device_id = db.execute(
            "INSERT INTO devices(name,token_digest,created_at) VALUES(?,?,?) RETURNING id",
            (name, digest(token), now()),
        ).fetchone()[0]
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
