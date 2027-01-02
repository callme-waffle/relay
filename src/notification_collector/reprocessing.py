import json
import secrets
from collections import Counter

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .database import claim_lock, clock, connect, lock_retention, now, shared
from .ingestion import canonical
from .notifications import DAY, midnight
from .retention import candidates, current, delete_rows, session
from .rule_policy import ERRORS, STATUS, process

router = APIRouter(prefix="/rules/{rid}/past")


def activation(db, rid, revision):
    row = db.execute(
        """SELECT a.boundary,r.version,v.definition FROM activations a JOIN rules r ON r.id=a.rule_id
        JOIN rule_versions v ON (r.id,r.version)=(v.rule_id,v.version)
        WHERE r.id=? AND r.active=1 AND a.revision=r.revision AND r.revision=?""",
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
            clause, args = (
                "n.id IN (SELECT CAST(value AS BIGINT) FROM json_each(CAST(? AS TEXT)))",
                [json.dumps(values)],
            )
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
                "SELECT id FROM notifications WHERE id IN (SELECT CAST(value AS BIGINT) FROM json_each(CAST(? AS TEXT))) ORDER BY id",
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


@router.post("/run")
def start_batch(request: Request, rid: int, token: str = Form(...)):
    with connect(request.app.state.db, write=True) as db:
        lock_retention(db, reading=True)
        preview = db.execute(
            """DELETE FROM past_previews WHERE session=? AND token=? AND rule_id=?
           RETURNING revision,selection""",
            (session(request), token, rid),
        ).fetchone()
        if not preview:
            raise HTTPException(409, "미리보기를 다시 확인하세요.")
        rule = activation(db, rid, preview["revision"])
        selection = json.loads(preview["selection"])
        bid = db.execute(
            "INSERT INTO reprocess_batches(rule_id,version,total,created_at) VALUES(?,?,?,?) RETURNING id",
            (rid, rule["version"], len(selection), now()),
        ).fetchone()[0]
        db.execute(
            """INSERT INTO reprocess_items(batch,notification_id)
            SELECT ?,id FROM notifications WHERE id IN (SELECT CAST(value AS BIGINT) FROM json_each(CAST(? AS TEXT)))""",
            (bid, preview["selection"]),
        )
    return RedirectResponse(f"/rules/{rid}/past/{bid}", 303)


@router.get("/{bid}")
def report(request: Request, rid: int, bid: int):
    with connect(request.app.state.db) as db:
        batch = db.execute(
            "SELECT * FROM reprocess_batches WHERE id=? AND rule_id=?", (bid, rid)
        ).fetchone()
        if not batch:
            raise HTTPException(404)
        items = db.execute(
            "SELECT * FROM reprocess_items WHERE batch=? ORDER BY notification_id", (bid,)
        ).fetchall()
    counts = Counter(i["status"] for i in items)
    counts["skipped"] += batch["total"] - len(items)
    return request.app.state.pages.TemplateResponse(
        request,
        "batch.html",
        {
            "batch": batch,
            "items": items,
            "counts": counts,
            "errors": ERRORS,
            "statuses": {
                **STATUS,
                "pending": "대기",
                "running": "진행 중",
                "skipped": "최신 결과 유지",
            },
        },
    )


@router.post("/{bid}/retry")
def retry(request: Request, rid: int, bid: int):
    with connect(request.app.state.db, write=True) as db:
        db.execute(
            """UPDATE reprocess_items SET status='pending',error=NULL,available_at=0
            WHERE batch=? AND status IN ('error','extraction_failed')
            AND EXISTS(SELECT 1 FROM reprocess_batches WHERE id=? AND rule_id=?)""",
            (bid, bid, rid),
        )
    return RedirectResponse(f"/rules/{rid}/past/{bid}", 303)


def step(path):
    due = """SELECT batch,notification_id FROM reprocess_items WHERE status IN ('pending','running')
        AND available_at<=? ORDER BY batch,notification_id LIMIT 1"""
    if not shared(path):
        with connect(path) as db:
            if not db.execute(due, (now(),)).fetchone():
                return False
    with connect(path, write=True) as db:
        item = db.execute(due + claim_lock(db), (clock(db, now),)).fetchone()
        if not item:
            return False
        bid, nid = item
        attempt = db.execute(
            """UPDATE reprocess_items SET status='running',attempts=attempts+1,
          available_at=? WHERE batch=? AND notification_id=? RETURNING attempts""",
            (clock(db, now) + 60_000_000, bid, nid),
        ).fetchone()[0]
        rid, version, definition, payload = db.execute(
            """SELECT b.rule_id,b.version,v.definition,n.payload
            FROM reprocess_batches b JOIN rule_versions v ON (b.rule_id,b.version)=(v.rule_id,v.version)
            JOIN notifications n ON n.id=? WHERE b.id=?""",
            (nid, bid),
        ).fetchone()
    try:
        result = process(
            {**json.loads(definition), "id": rid}, json.loads(payload), source="reprocess"
        )
    except Exception:  # noqa: BLE001 - isolate each rule without logging its inputs
        result = {"status": "error", "error": "engine_error"}
    with connect(path, write=True) as db:
        lock_retention(db)
        lease = db.execute(
            """SELECT available_at FROM reprocess_items
               WHERE batch=? AND notification_id=? AND status='running' AND attempts=?"""
            + claim_lock(db),
            (bid, nid, attempt),
        ).fetchone()
        if not lease or lease[0] <= clock(db, now):
            return True
        if db.execute(
            """SELECT 1 FROM current_results WHERE notification_id=? AND rule_id=?
            AND (version>? OR (version=? AND batch>?))""",
            (nid, rid, version, version, bid),
        ).fetchone():
            result = {"status": "skipped"}
        data = canonical(result["values"]) if result["status"] == "success" else None
        changed = db.execute(
            """UPDATE reprocess_items SET status=?,error=?,payload=?,size=?,available_at=0
            WHERE batch=? AND notification_id=? AND status='running' AND attempts=?""",
            (
                result["status"],
                result.get("error"),
                data,
                len((data or "").encode()),
                bid,
                nid,
                attempt,
            ),
        )
        if changed.rowcount and data:
            instant = clock(db, now)
            delete_rows(db, candidates(db, current(db)[0], instant), instant)
    return True
