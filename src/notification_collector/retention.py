import asyncio
import logging
import secrets
from contextlib import asynccontextmanager
from dataclasses import dataclass

from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from .auth import COOKIE, digest
from .database import ERRORS, RECEIPT_TTL, clock, connect, lock_retention, now

router = APIRouter()
DAY = 86400 * 1000000
INTERVAL = 60


@dataclass(frozen=True)
class Policy:
    days: int | None = None
    capacity: int | None = None

    @property
    def label(self):
        parts = []
        if self.days:
            parts.append(f"{self.days:,}일")
        if self.capacity:
            parts.append(f"{self.capacity:,}바이트")
        return " 또는 ".join(parts) or "영구 보관"


def current(db):
    row = db.execute("SELECT * FROM retention WHERE id=1").fetchone()
    return Policy(row["days"], row["capacity"]), row["revision"]


SIZES = """SELECT n.id,n.stored_at,CAST(n.size+coalesce((
    SELECT sum(e.size) FROM rule_runs r JOIN extraction_results e ON e.run_id=r.id
    WHERE r.notification_id=n.id),0)+coalesce((SELECT sum(size) FROM reprocess_items WHERE notification_id=n.id),0) AS BIGINT) size FROM notifications n"""


def total_size(db):
    return db.execute(
        f"SELECT CAST(coalesce(sum(size),0) AS BIGINT) FROM ({SIZES}) sizes"
    ).fetchone()[0]


def candidates(db, policy, instant):
    if not policy.days and not policy.capacity:
        return []
    cutoff = instant - policy.days * DAY if policy.days else None
    excess = total_size(db) - policy.capacity if policy.capacity else 0
    selected = []
    for row in db.execute(SIZES + " ORDER BY n.stored_at,n.id"):
        if excess <= 0 and (cutoff is None or row["stored_at"] > cutoff):
            break
        selected.append((row["id"], row["size"]))
        excess -= row["size"]
    return selected


def screen(request, error=None, status=200, **data):
    with connect(request.app.state.db) as db:
        policy, _ = current(db)
        total = total_size(db)
    return request.app.state.pages.TemplateResponse(
        request,
        "retention.html",
        {"policy": policy, "total": total, "error": error, **data},
        status_code=status,
    )


@router.get("/retention")
def settings(request: Request):
    return screen(request)


def positive(value):
    if not value.strip():
        return None
    if not value.isdecimal() or not 0 < int(value) <= 2**63 - 1:
        raise ValueError
    return int(value)


def session(request):
    return digest(request.cookies[COOKIE])


@router.post("/retention/preview")
def preview(request: Request, days: str = Form(""), capacity: str = Form("")):
    try:
        policy = Policy(positive(days), positive(capacity))
    except ValueError:
        return screen(request, "한도는 양의 정수로 입력하거나 비워 주세요.", 400)
    token = secrets.token_urlsafe()
    with connect(request.app.state.db, write=True) as db:
        lock_retention(db)
        _, revision = current(db)
        rows = candidates(db, policy, clock(db, now))
        db.execute(
            "INSERT INTO previews VALUES(?,?,?,?,?) ON CONFLICT(session) DO UPDATE SET token=excluded.token,days=excluded.days,capacity=excluded.capacity,fingerprint=excluded.fingerprint",
            (session(request), token, policy.days, policy.capacity, digest(repr((revision, rows)))),
        )
    return screen(
        request, proposal=policy, token=token, count=len(rows), size=sum(row[1] for row in rows)
    )


@router.post("/retention/{action}")
def confirm(request: Request, action: str, token: str = Form(...)):
    with connect(request.app.state.db, write=True) as db:
        lock_retention(db)
        ticket = db.execute(
            "SELECT * FROM previews WHERE session=? AND token=?", (session(request), token)
        ).fetchone()
        if ticket and action in ("apply", "cancel"):
            db.execute("DELETE FROM previews WHERE session=?", (session(request),))
            if action == "cancel":
                return RedirectResponse("/retention", 303)
            policy = Policy(ticket["days"], ticket["capacity"])
            _, revision = current(db)
            instant = clock(db, now)
            rows = candidates(db, policy, instant)
            if digest(repr((revision, rows))) == ticket["fingerprint"]:
                db.execute(
                    "UPDATE retention SET days=?,capacity=?,revision=revision+1 WHERE id=1",
                    (policy.days, policy.capacity),
                )
                delete_rows(db, rows, instant)
                return RedirectResponse("/retention", 303)
    return screen(
        request, "미리보기가 만료되었거나 삭제 대상이 변경되었습니다. 다시 확인해 주세요.", 409
    )


def delivery_digest(device_id, delivery_id):
    return digest(f"{device_id}:" + delivery_id)


def delete_rows(db, rows, instant):
    db.execute("DELETE FROM receipt_log WHERE received_at<=?", (instant - RECEIPT_TTL,))
    db.execute(
        "DELETE FROM delivery_jobs WHERE updated<=? AND status NOT IN ('sending','waiting','pending')",
        (instant - 30 * DAY,),
    )
    db.execute(
        "DELETE FROM delivery_attempts WHERE created_at<=? AND status!='sending'",
        (instant - 30 * DAY,),
    )
    db.execute("DELETE FROM query_history WHERE created_at<=?", (instant - 30 * DAY,))
    db.execute("DELETE FROM deleted_deliveries WHERE expires<=?", (instant,))
    for nid, _ in rows:
        device, delivery = db.execute(
            "SELECT device_id,delivery_id FROM notifications WHERE id=?", (nid,)
        ).fetchone()
        db.execute(
            "INSERT INTO deleted_deliveries VALUES(?,?)",
            (delivery_digest(device, delivery), instant + 30 * DAY),
        )
        db.execute("DELETE FROM notifications WHERE id=?", (nid,))


def cleanup(path):
    with connect(path, write=True) as db:
        lock_retention(db)
        instant = clock(db, now)
        policy, _ = current(db)
        delete_rows(db, candidates(db, policy, instant), instant)


def cleanup_after_write(path):
    try:
        cleanup(path)
    except ERRORS:
        # The receipt has committed. Keep its outcome stable even if cleanup needs a retry.
        logging.getLogger(__name__).error("보관 정리 실패. 다음 주기에 재시도합니다.")


async def periodic(path, stop):
    while not stop.is_set():
        try:
            await asyncio.wait_for(stop.wait(), timeout=INTERVAL)
        except TimeoutError:
            await asyncio.to_thread(cleanup_after_write, path)


@asynccontextmanager
async def lifespan(app):
    await asyncio.to_thread(cleanup, app.state.db)
    stop = asyncio.Event()
    tasks = []
    if app.state.role == "ingest":
        from .delivery import sender
        from .processing import worker

        tasks = [
            asyncio.create_task(f(app.state.db, stop)) for f in (periodic, worker, sender, sender)
        ]
    try:
        yield
    finally:
        stop.set()
        await asyncio.gather(*tasks)
