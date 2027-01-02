"""Durable recipient-specific delivery with explicit retry only."""

import asyncio
import http.client
import ipaddress
import json
import os
import socket
import ssl
from pathlib import Path
from urllib.parse import urlunsplit

from fastapi import APIRouter, Form, HTTPException, Request
from fastapi.responses import RedirectResponse

from .database import ERRORS, claim_lock, clock, connect, now, shared
from .delivery_targets import endpoint

router = APIRouter()
LABELS = {
    "waiting": "규칙 처리 대기",
    "pending": "발송 대기",
    "sending": "전송 중",
    "success": "성공",
    "failed": "실패",
    "uncertain": "응답 불확실 · 중복 전송 위험",
    "skipped": "조건 미충족 또는 연결 변경",
}


def capture(db, nid, instant):
    db.execute(
        """INSERT INTO delivery_jobs(notification_id,target,revision,rule_id,updated)
        SELECT ?,t.id,t.revision,t.rule_id,? FROM delivery_targets t JOIN rules r ON t.rule_id=r.id
        WHERE t.active=1 AND r.active=1""",
        (nid, instant),
    )


def prepare(db, nid, rid, run_id, result):
    # Called only while saving an original receipt run, never on replay or preview.
    db.execute(
        """UPDATE delivery_jobs SET run_id=?,updated=?,status=CASE WHEN EXISTS(
        SELECT 1 FROM delivery_targets t WHERE t.id=delivery_jobs.target AND t.active=1
        AND t.revision=delivery_jobs.revision AND (? OR (? AND t.originals!='[]')))
        THEN 'pending' ELSE 'skipped' END
        WHERE notification_id=? AND rule_id=? AND status='waiting'""",
        (
            run_id,
            now(),
            result["status"] == "success",
            result["status"] == "extraction_failed" and result.get("action") == "forward",
            nid,
            rid,
        ),
    )


def dial(host, port):
    # Resolve once and use exactly the checked address. No proxies or redirects.
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    for _, _, _, _, addr in addresses:
        ip = ipaddress.ip_address(addr[0])
        if not ip.is_global or ip.is_multicast or str(ip).startswith("100.0."):
            raise ValueError
    return socket.create_connection(addresses[0][4][:2], timeout=5)


def secret_header(name):
    if not name:
        return {}
    path = Path(os.getenv("DELIVERY_SECRETS", "/run/collector-targets"))
    if (
        not name.isascii()
        or not name.replace("-", "").replace("_", "").isalnum()
        or (path / name).is_symlink()
    ):
        raise ValueError
    token = (path / name).read_text().rstrip("\r\n")
    if not token or not token.isascii() or not token.isprintable():
        raise ValueError
    return {"Authorization": "Bearer " + token}


def transmit(job, check):
    sent = False
    conn = None
    try:
        url = endpoint(job["url"])
        headers = {"Content-Type": "application/json", **secret_header(job["secret"])}
        body = json.dumps(job["data"], ensure_ascii=False).encode()
        ctx = ssl.create_default_context()
        conn = http.client.HTTPSConnection(url.hostname, url.port, timeout=5, context=ctx)
        with dial(url.hostname, url.port or 443) as raw:
            conn.sock = ctx.wrap_socket(raw, server_hostname=url.hostname)
            if not check():
                return "skipped", None
            sent = True
            conn.request(
                job["method"], urlunsplit(("", "", url.path or "/", "", "")), body, headers
            )
            code = conn.getresponse().status
            return ("success" if 200 <= code < 300 else "failed"), code
    except (OSError, ValueError, http.client.HTTPException, *ERRORS):
        return ("uncertain" if sent else "failed"), None
    finally:
        if conn:
            conn.close()


SEND_TIMEOUT = 60_000_000


def claim(path):
    if not shared(path):
        due = """SELECT 1 FROM delivery_jobs WHERE status='pending'
                 OR (status='sending' AND updated<=?) LIMIT 1"""
        with connect(path) as db:
            if not db.execute(due, (now() - SEND_TIMEOUT,)).fetchone():
                return
    with connect(path, write=True) as db:
        instant = clock(db, now)
        # Lock in job -> attempt order, including completion and recovery.
        stale = db.execute(
            """SELECT id,attempts FROM delivery_jobs WHERE status='sending' AND updated<=?
               ORDER BY id LIMIT 100"""
            + claim_lock(db),
            (instant - SEND_TIMEOUT,),
        ).fetchall()
        for jid, attempt in stale:
            db.execute(
                "UPDATE delivery_jobs SET status='uncertain',updated=? WHERE id=?", (instant, jid)
            )
            db.execute(
                """UPDATE delivery_attempts SET status='uncertain'
                WHERE job=? AND attempt=? AND status='sending'""",
                (jid, attempt),
            )
        row = db.execute(
            """SELECT j.id,j.revision,j.attempts,t.url,t.method,t.secret,t.fields,t.originals,
          t.active,t.revision live,r.status,r.action,r.source,e.payload,n.payload original
          FROM delivery_jobs j JOIN delivery_targets t ON t.id=j.target JOIN notifications n ON n.id=j.notification_id
          JOIN rule_runs r ON r.id=j.run_id LEFT JOIN extraction_results e ON e.run_id=j.run_id
          WHERE j.status='pending' ORDER BY j.attempts,j.id LIMIT 1"""
            + claim_lock(db, delivery=True)
        ).fetchone()
        if not row:
            return
        data = {}
        if row["source"] == "new" and row["active"] and row["live"] == row["revision"]:
            if row["status"] == "success":
                values = json.loads(row["payload"])
                data = {k: values[k] for k in json.loads(row["fields"]) if k in values}
            elif row["status"] == "extraction_failed" and row["action"] == "forward":
                values = json.loads(row["original"])
                data = {k: values[k] for k in json.loads(row["originals"]) if k in values}
        if not data:
            db.execute("UPDATE delivery_jobs SET status='skipped' WHERE id=?", (row["id"],))
            return
        instant = clock(db, now)
        attempt = row["attempts"] + 1
        db.execute(
            "UPDATE delivery_jobs SET status='sending',attempts=?,updated=? WHERE id=?",
            (attempt, instant, row["id"]),
        )
        db.execute(
            "INSERT INTO delivery_attempts VALUES(?,?,?,'sending',NULL)",
            (row["id"], attempt, instant),
        )
        return {
            "id": row["id"],
            "attempt": attempt,
            "data": data,
            "url": row["url"],
            "secret": row["secret"],
            "method": row["method"],
        }


def step(path):
    job = claim(path)
    if not job:
        return False
    args = job["id"], job["attempt"]

    def valid():
        with connect(path) as db:
            return db.execute(
                """SELECT 1 FROM delivery_jobs j JOIN delivery_targets t ON j.target=t.id
               WHERE j.id=? AND j.attempts=? AND j.status='sending' AND t.active=1 AND t.revision=j.revision AND j.updated>?""",
                (*args, clock(db, now) - SEND_TIMEOUT),
            ).fetchone()

    status, code = transmit(job, valid)
    with connect(path, write=True) as db:
        current = db.execute(
            "SELECT updated FROM delivery_jobs WHERE id=? AND attempts=? AND status='sending'"
            + claim_lock(db),
            args,
        ).fetchone()
        if current:
            instant = clock(db, now)
            if current[0] <= instant - SEND_TIMEOUT:
                status, code = "uncertain", None
            db.execute(
                "UPDATE delivery_jobs SET status=?,updated=? WHERE id=?",
                (status, instant, job["id"]),
            )
            db.execute(
                """UPDATE delivery_attempts SET status=?,code=?
                WHERE job=? AND attempt=? AND status='sending'""",
                (status, code, *args),
            )
    return True


async def sender(path, stop):
    while not stop.is_set():
        try:
            if await asyncio.to_thread(step, path):
                continue
        except (*ERRORS, ValueError, OSError):
            # After a crash, the claimed request becomes uncertain, never automatically resent.
            pass
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.5)
        except TimeoutError:
            pass


@router.get("/deliveries")
def history(request: Request):
    with connect(request.app.state.db) as db:
        items = db.execute("""SELECT j.*,t.name,t.active=1 AND t.revision=j.revision AS valid
          FROM delivery_jobs j JOIN delivery_targets t ON j.target=t.id ORDER BY j.updated DESC,j.id DESC LIMIT 100""").fetchall()
        attempts = {
            i["id"]: db.execute(
                "SELECT * FROM delivery_attempts WHERE job=? ORDER BY attempt", (i["id"],)
            ).fetchall()
            for i in items
        }
    return request.app.state.pages.TemplateResponse(
        request, "deliveries.html", {"items": items, "labels": LABELS, "attempts": attempts}
    )


@router.post("/deliveries/{jid}/retry")
def retry(request: Request, jid: int, attempt: int = Form(...), confirm: bool = Form(False)):
    with connect(request.app.state.db, write=True) as db:
        if (
            not confirm
            or not db.execute(
                """UPDATE delivery_jobs SET status='pending',updated=?
           WHERE id=? AND attempts=? AND status IN ('failed','uncertain')
           AND EXISTS(SELECT 1 FROM delivery_targets t WHERE t.id=delivery_jobs.target
            AND t.active=1 AND t.revision=delivery_jobs.revision)""",
                (now(), jid, attempt),
            ).rowcount
        ):
            raise HTTPException(409, "전송 상태와 중복 가능성을 다시 확인하세요.")
    return RedirectResponse("/deliveries", 303)
