import json
import secrets

from fastapi import APIRouter, Form, HTTPException, Request

from .database import connect
from .notifications import DAY, midnight
from .retention import session
from .rule_policy import ERRORS, STATUS, process

router = APIRouter(prefix="/rules/{rid}/past")


def activation(db, rid, revision):
    row = db.execute(
        """SELECT a.boundary,r.version,v.definition FROM activations a JOIN rules r ON r.id=a.rule_id
        JOIN rule_versions v ON (r.id,r.version)=(v.rule_id,v.version)
        WHERE r.id=? AND r.active AND a.revision=r.revision AND r.revision=?""",
        (rid, revision),
    ).fetchone()
    if not row:
        raise HTTPException(409, "규칙이 변경되었습니다. 현재 적용 상태를 다시 확인하세요.")
    return row


def render(request, **kw):
    return request.app.state.pages.TemplateResponse(
        request, "past.html", {"statuses": STATUS, "errors": ERRORS, **kw}
    )


@router.get("")
def select(request: Request, rid: int, revision: int, page: int = 1):
    if not 1 <= page <= 2**31:
        raise HTTPException(400)
    with connect(request.app.state.db) as db:
        rule = activation(db, rid, revision)
        items = db.execute(
            """SELECT id,stored_at,json_extract(payload,'$.app') app,
            substr(coalesce(json_extract(payload,'$.title'),json_extract(payload,'$.body')),1,80) title
            FROM notifications WHERE id<=? ORDER BY stored_at DESC,id DESC LIMIT 31 OFFSET ?""",
            (rule["boundary"], (page - 1) * 30),
        ).fetchall()
    return render(
        request, rid=rid, revision=revision, items=items[:30], page=page, more=len(items) > 30
    )


@router.post("/preview")
async def preview(
    request: Request,
    rid: int,
    revision: int = Form(...),
    start: str = Form(""),
    end: str = Form(""),
    numbers: str = Form(""),
):
    from starlette.concurrency import run_in_threadpool

    ids = (await request.form()).getlist("selected")
    ids.extend(numbers.replace(",", " ").split())
    return await run_in_threadpool(compare, request, rid, revision, start, end, ids)


def compare(request, rid, revision, start, end, ids):
    try:
        if ids and not (start or end):
            values = sorted({int(v) for v in ids})
            if not all(0 < n < 2**63 for n in values):
                raise ValueError
            clause, args = "n.id IN (SELECT value FROM json_each(?))", [json.dumps(values)]
        elif not ids and start and end and midnight(start) <= midnight(end):
            clause, args = (
                "n.stored_at>=? AND n.stored_at<?",
                [midnight(start), midnight(end) + DAY],
            )
        else:
            raise ValueError
    except ValueError:
        raise HTTPException(400, "기간 또는 개별 원본 중 한 방식으로 선택하세요.") from None
    path = request.app.state.db
    with connect(path) as db:
        rule = activation(db, rid, revision)
        rows = db.execute(
            f"""SELECT n.id,n.payload,c.status,c.payload previous,c.version,j.status job
         FROM notifications n JOIN jobs j ON j.notification_id=n.id LEFT JOIN current_results c
         ON c.notification_id=n.id AND c.rule_id=? WHERE n.id<=? AND {clause} ORDER BY n.id""",
            (rid, rule["boundary"], *args),
        ).fetchall()
    definition = {**json.loads(rule["definition"]), "id": rid}
    changes = {}
    for row in rows:
        if row["job"] in ("running", "pending"):
            raise HTTPException(409, "최초 처리 중인 항목이 있습니다. 처리 후 다시 확인하세요.")
        result = process(definition, json.loads(row["payload"]), source="reprocess")
        changes[row["id"]] = (row, result)
    token = secrets.token_urlsafe()
    with connect(path, write=True) as db:
        activation(db, rid, revision)
        targets = [
            r[0]
            for r in db.execute(
                "SELECT id FROM notifications WHERE id IN (SELECT value FROM json_each(?)) ORDER BY id",
                (json.dumps(list(changes)),),
            )
        ]
        if not targets:
            raise HTTPException(400, "적용 이전에 저장한 원본 중 보관 중인 대상이 없습니다.")
        db.execute("DELETE FROM past_previews WHERE session=?", (session(request),))
        db.execute(
            "INSERT INTO past_previews VALUES(?,?,?,?,?)",
            (session(request), token, rid, revision, json.dumps(targets)),
        )
    return render(
        request,
        rid=rid,
        revision=revision,
        changes=[changes[n] for n in targets],
        token=token,
        version=rule["version"],
    )
