import json
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request

from .database import connect

router = APIRouter()
FIELDS = {
    "app": "앱",
    "title": "제목",
    "subtitle": "부제목",
    "body": "본문",
    "sender": "발송지",
    "received_at": "기기 수신 시각",
    "date_text": "기기 날짜 표시",
    "delivery_id": "전송 번호",
}
PAGE = 30
DAY = 86_400_000_000


def midnight(text):
    return (date.fromisoformat(text) - date(1970, 1, 1)).days * DAY


@router.get("/notifications")
def search(
    request: Request, app: str = "", start: str = "", end: str = "", q: str = "", page: int = 1
):
    args = {"app": app, "start": start, "end": end, "q": q}
    where = []
    params = []
    try:
        if start:
            where.append("stored_at>=?")
            params.append(midnight(start))
        if end:
            where.append("stored_at<?")
            params.append(midnight(end) + DAY)
        if start and end and params[0] >= params[1]:
            raise ValueError
        if not 1 <= page <= 2**31:
            raise ValueError
    except ValueError:
        return request.app.state.pages.TemplateResponse(
            request,
            "notifications.html",
            {"args": args, "error": "조회 기간과 페이지를 확인해 주세요."},
            status_code=400,
        )
    if app:
        where.append("json_extract(payload,'$.app')=?")
        params.append(app)
    if q:
        keys = ("app", "title", "subtitle", "body", "sender")
        where.append(
            "("
            + " OR ".join(f"instr(json_extract(payload,'$.{key}'), ?) > 0" for key in keys)
            + ")"
        )
        params.extend([q] * len(keys))
    clause = " AND ".join(where) or "1"
    with connect(request.app.state.db) as db:
        total = db.execute("SELECT count(*) FROM notifications WHERE " + clause, params).fetchone()[
            0
        ]
        rows = db.execute(
            "SELECT id,stored_at,payload FROM notifications WHERE "
            + clause
            + " ORDER BY stored_at DESC,id DESC LIMIT ? OFFSET ?",
            [*params, PAGE, (page - 1) * PAGE],
        ).fetchall()
    items = [(r["id"], r["stored_at"], json.loads(r["payload"])) for r in rows]
    return request.app.state.pages.TemplateResponse(
        request,
        "notifications.html",
        {
            "args": args,
            "items": items,
            "total": total,
            "page": page,
            "more": page * PAGE < total,
            "query": urlencode(args),
        },
    )


@router.get("/notifications/{nid}")
def detail(request: Request, nid: int):
    with connect(request.app.state.db) as db:
        row = db.execute(
            "SELECT n.*,d.name FROM notifications n JOIN devices d ON d.id=n.device_id WHERE n.id=?",
            (nid,),
        ).fetchone()
    if not row:
        raise HTTPException(404, "원본을 찾을 수 없습니다.")
    return request.app.state.pages.TemplateResponse(
        request,
        "detail.html",
        {"row": row, "payload": json.loads(row["payload"]), "fields": FIELDS},
    )
