"""Durable processing of frozen receipt-time rule versions."""

import asyncio
import json
import logging

from .database import (
    ERRORS,
    OPERATIONAL_ERRORS,
    claim_lock,
    clock,
    connect,
    lock_retention,
    now,
    shared,
)
from .ingestion import canonical
from .retention import candidates, current, delete_rows
from .rule_policy import process

SECOND = 1_000_000
LEASE = 60 * SECOND
DELAYS = (5 * SECOND, 30 * SECOND)
MAX_ATTEMPTS = len(DELAYS) + 1
DUE = """SELECT * FROM jobs WHERE source='new' AND status IN ('pending','running')
       AND available_at<=? ORDER BY available_at,notification_id LIMIT 1"""


def claim(path):
    if not shared(path):
        with connect(path) as db:
            if not db.execute(DUE, (now(),)).fetchone():
                return None
    with connect(path, write=True) as db:
        job = db.execute(DUE + claim_lock(db), (clock(db, now),)).fetchone()
        if not job:
            return None
        nid = job["notification_id"]
        attempt = job["attempts"] + 1
        db.execute(
            "UPDATE jobs SET status='running',attempts=?,available_at=? WHERE notification_id=?",
            (attempt, clock(db, now) + LEASE, nid),
        )
        return nid, attempt, json.loads(job["rule_versions"])


def owned(db, nid, attempt):
    row = db.execute(
        "SELECT available_at FROM jobs WHERE notification_id=? AND attempts=? AND status='running'"
        + claim_lock(db),
        (nid, attempt),
    ).fetchone()
    return row is not None and row[0] > clock(db, now)


def save_run(db, nid, rid, version, result):
    run_id = db.execute(
        """INSERT INTO rule_runs
        (notification_id,rule_id,version,source,status,action,error,created_at)
        VALUES(?,?,?,'new',?,?,?,?) RETURNING id""",
        (nid, rid, version, result["status"], result.get("action"), result.get("error"), now()),
    ).fetchone()[0]
    from .delivery import prepare

    prepare(db, nid, rid, run_id, result)
    if result["status"] == "success":
        data = canonical(result["values"])
        db.execute(
            "INSERT INTO extraction_results VALUES(?,?,?)", (run_id, data, len(data.encode()))
        )
        instant = clock(db, now)
        policy, _ = current(db)
        delete_rows(db, candidates(db, policy, instant), instant)


def run_job(path, nid, attempt, versions):
    with connect(path) as db:
        row = db.execute("SELECT payload FROM notifications WHERE id=?", (nid,)).fetchone()
        if not row:
            return
        payload = json.loads(row[0])
        done = {
            r[0]
            for r in db.execute(
                "SELECT rule_id FROM rule_runs WHERE notification_id=? AND source='new'", (nid,)
            )
        }
    retry = False
    for rid, version in versions:
        if rid in done:
            continue
        with connect(path) as db:
            if not owned(db, nid, attempt):
                return
            definition = db.execute(
                "SELECT definition FROM rule_versions WHERE rule_id=? AND version=?", (rid, version)
            ).fetchone()[0]
        # No database lock during execution. A later claim invalidates this attempt.
        if attempt > MAX_ATTEMPTS:
            result = {"status": "error", "error": "interrupted"}
        else:
            try:
                rule = {**json.loads(definition), "id": rid}
                result = process(rule, payload, source="new")
            except Exception:  # noqa: BLE001 - isolate each user rule from its siblings
                # Never include the exception message or input text in operational logs.
                result = {"status": "error", "error": "engine_error"}
        with connect(path, write=True) as db:
            # Always take the cleanup lock before a job lock to avoid lock inversion.
            lock_retention(db)
            if not owned(db, nid, attempt):
                return
            if result.get("error") == "engine_error" and attempt < MAX_ATTEMPTS:
                retry = True
            else:
                save_run(db, nid, rid, version, result)
            db.execute(
                "UPDATE jobs SET available_at=? WHERE notification_id=?",
                (clock(db, now) + LEASE, nid),
            )
    with connect(path, write=True) as db:
        if not owned(db, nid, attempt):
            return
        failed = db.execute(
            "SELECT 1 FROM rule_runs WHERE notification_id=? AND status='error'", (nid,)
        ).fetchone()
        status = "pending" if retry else "failed" if failed else "completed"
        due = clock(db, now) + DELAYS[attempt - 1] if retry else 0
        db.execute(
            "UPDATE jobs SET status=?,available_at=? WHERE notification_id=?", (status, due, nid)
        )


def step(path):
    job = claim(path)
    if not job:
        return False
    try:
        run_job(path, *job)
    except OPERATIONAL_ERRORS:
        nid, attempt, _ = job
        if attempt < MAX_ATTEMPTS:
            with connect(path, write=True) as db:
                if owned(db, nid, attempt):
                    db.execute(
                        "UPDATE jobs SET status='pending',available_at=? WHERE notification_id=?",
                        (clock(db, now) + DELAYS[attempt - 1], nid),
                    )
        raise
    return True


async def worker(path, stop):
    from .reprocessing import step as past_step

    first, second = step, past_step
    while not stop.is_set():
        try:
            first, second = second, first
            if await asyncio.to_thread(first, path) or await asyncio.to_thread(second, path):
                continue
        except (*ERRORS, ValueError, TypeError, KeyError):
            logging.getLogger(__name__).error(
                "처리 작업이 중단되었습니다. 대기열을 다시 확인합니다."
            )
        try:
            await asyncio.wait_for(stop.wait(), timeout=0.25)
        except TimeoutError:
            pass
