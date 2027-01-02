import json
import re
from datetime import datetime
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .auth import digest
from .database import clock, connect, lock_configuration, lock_retention, now, shared
from .retention import cleanup_after_write, delivery_digest

router = APIRouter()
CONTENT = {"app", "title", "subtitle", "body", "sender"}
FIELDS = CONTENT | {"received_at", "date_text", "delivery_id"}


def canonical(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def unique_fields(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError
    return result


def parse(raw):
    data = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_fields)
    if not isinstance(data, dict) or data.keys() - FIELDS:
        raise ValueError
    if any(v is not None and not isinstance(v, str) for v in data.values()):
        raise ValueError
    if "delivery_id" in data and not (data["delivery_id"] or "").strip():
        raise ValueError
    if not any((data.get(k) or "").strip() for k in CONTENT):
        raise ValueError
    date = data.get("received_at")
    if date is not None:
        if not re.fullmatch(
            r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-](?:[01][0-9]|2[0-3]):[0-5][0-9])",
            date,
        ):
            raise ValueError
        datetime.fromisoformat(date)
    if "delivery_id" not in data:
        data["delivery_id"] = str(uuid4())
    payload = canonical(data)
    return data["delivery_id"], payload, len(payload.encode())


def authenticate(db, token_digest, *, lock=False):
    device = db.execute(
        "SELECT id FROM devices WHERE token_digest=? AND revoked_at IS NULL"
        + (" FOR UPDATE" if lock else ""),
        (token_digest,),
    ).fetchone()
    if not device:
        raise HTTPException(401, "기기 인증 실패")
    return device[0]


def record_receipt(db, device, instant, status, code, nid=None):
    db.execute(
        "INSERT INTO receipt_log(device_id,received_at,code,notification_id) VALUES(?,?,?,?)",
        (device, instant, code, nid),
    )
    db.execute(
        "UPDATE devices SET last_status=?,last_received=coalesce(?,last_received) WHERE id=?",
        (status, instant if code in (200, 201) else None, device),
    )


def store(path, token_digest, delivery_id, payload, size, *, cleanup=True):
    with connect(path, write=True) as db:
        # Exclude deletion through the tombstone check and freeze the configuration
        # through capture. Only receipts for the same device need to wait on each other.
        lock_retention(db, reading=True)
        lock_configuration(db, reading=True)
        device = authenticate(db, token_digest, lock=shared(path))
        instant = clock(db, now)
        key = (device, delivery_id)
        if db.execute(
            "SELECT 1 FROM deleted_deliveries WHERE digest=? AND expires>?",
            (delivery_digest(*key), instant),
        ).fetchone():
            record_receipt(db, device, instant, "deleted", 410)
            return JSONResponse({"status": "deleted"}, 410)
        row = db.execute(
            "SELECT id,payload FROM notifications WHERE device_id=? AND delivery_id=?", key
        ).fetchone()
        if row:
            if row["payload"] != payload:
                record_receipt(db, device, instant, "conflict", 409, row["id"])
                return JSONResponse({"status": "conflict"}, 409)
            nid, status, code = row["id"], "duplicate", 200
        else:
            nid = db.execute(
                "INSERT INTO notifications(device_id,delivery_id,payload,size,stored_at) VALUES(?,?,?,?,?) RETURNING id",
                (*key, payload, size, instant),
            ).fetchone()[0]
            versions = [
                list(r)
                for r in db.execute("SELECT id,version FROM rules WHERE active=1 ORDER BY id")
            ]
            db.execute(
                "INSERT INTO jobs(notification_id,rule_versions,status) VALUES(?,?,?)",
                (nid, canonical(versions), "pending" if versions else "completed"),
            )
            from .delivery import capture

            capture(db, nid, instant)
            status, code = "accepted", 201
        record_receipt(db, device, instant, status, code, nid)
    if cleanup and status == "accepted":
        cleanup_after_write(path)
    return JSONResponse(
        {"status": status, "notification_id": nid, "delivery_id": delivery_id}, code
    )


def record_invalid(path, key, code):
    with connect(path, write=True) as db:
        record_receipt(db, authenticate(db, key), now(), "invalid", code)


@router.post("/notifications")
async def receive(request: Request):
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "기기 인증 실패")
    path = request.app.state.db
    key = digest(token)
    with connect(path) as db:
        authenticate(db, key)
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        await run_in_threadpool(record_invalid, path, key, 415)
        raise HTTPException(415, "JSON 형식이 필요합니다.")
    try:
        values = parse(await request.body())
    except (ValueError, RecursionError):
        await run_in_threadpool(record_invalid, path, key, 422)
        raise HTTPException(422, "알림 항목을 확인해 주세요.") from None
    return await run_in_threadpool(
        store, path, key, *values, cleanup=request.app.state.role == "ingest"
    )
