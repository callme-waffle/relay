import json
from datetime import date
from urllib.parse import urlencode

from fastapi import APIRouter, HTTPException, Request

from .database import connect
from .rule_policy import ACTIONS, ERRORS, STATUS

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
    clause = " AND ".join(where) or "1=1"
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
        job = db.execute("SELECT * FROM jobs WHERE notification_id=?", (nid,)).fetchone()
        latest = db.execute(
            "SELECT * FROM current_results WHERE notification_id=? ORDER BY rule_id", (nid,)
        ).fetchall()
        runs = []
        for run in db.execute(
            """
            SELECT v.rule_id,v.version,json_extract(v.definition,'$.name') AS name,
                   r.status,r.error,r.action,e.payload,e.size
            FROM jobs j CROSS JOIN json_each(j.rule_versions) frozen
            JOIN rule_versions v ON v.rule_id=CAST(json_extract(frozen.value,'$[0]') AS BIGINT)
                AND v.version=CAST(json_extract(frozen.value,'$[1]') AS BIGINT)
            LEFT JOIN rule_runs r ON r.notification_id=j.notification_id
                AND r.rule_id=v.rule_id AND r.version=v.version AND r.source=j.source
            LEFT JOIN extraction_results e ON e.run_id=r.id
            WHERE j.notification_id=? ORDER BY frozen.key""",
            (nid,),
        ):
            runs.append(
                {**dict(run), "extracted": json.loads(run["payload"]) if run["payload"] else {}}
            )
    return request.app.state.pages.TemplateResponse(
        request,
        "detail.html",
        {
            "row": row,
            "payload": json.loads(row["payload"]),
            "fields": FIELDS,
            "job": job,
            "runs": runs,
            "latest": latest,
            "statuses": STATUS,
            "errors": ERRORS,
            "actions": ACTIONS,
        },
    )
