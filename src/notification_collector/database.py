import sqlite3
from contextlib import contextmanager
from pathlib import Path
from time import monotonic, sleep, time_ns

import psycopg

from . import postgres
from .connections import SCHEMA as CONNECTIONS
from .results import SCHEMA as RESULTS

RECEIPT_TTL = 30 * 86_400 * 1_000_000

DELIVERIES = """
CREATE TABLE IF NOT EXISTS delivery_jobs(
 id INTEGER PRIMARY KEY AUTOINCREMENT,
 notification_id INTEGER NOT NULL REFERENCES notifications ON DELETE CASCADE,
 target INTEGER NOT NULL REFERENCES delivery_targets, revision INTEGER NOT NULL,
 rule_id INTEGER NOT NULL, run_id INTEGER REFERENCES rule_runs ON DELETE CASCADE,
 status TEXT NOT NULL DEFAULT 'waiting', attempts INTEGER NOT NULL DEFAULT 0,
 updated INTEGER NOT NULL, UNIQUE(notification_id,target));
CREATE INDEX IF NOT EXISTS send_status ON delivery_jobs(status,updated);
CREATE TABLE IF NOT EXISTS delivery_attempts(
 job INTEGER NOT NULL REFERENCES delivery_jobs ON DELETE CASCADE,
 attempt INTEGER NOT NULL,created_at INTEGER NOT NULL,status TEXT NOT NULL,code INTEGER,
 PRIMARY KEY(job,attempt));
"""

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sessions (
    digest TEXT PRIMARY KEY,
    csrf TEXT NOT NULL,
    expires INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS retention (
    id INTEGER PRIMARY KEY CHECK(id=1),
    days INTEGER CHECK(days>0),
    capacity INTEGER CHECK(capacity>0),
    revision INTEGER NOT NULL DEFAULT 0
);
INSERT INTO retention(id) VALUES(1) ON CONFLICT(id) DO NOTHING;
CREATE TABLE IF NOT EXISTS previews (
    session TEXT PRIMARY KEY REFERENCES sessions(digest) ON DELETE CASCADE,
    token TEXT NOT NULL,
    days INTEGER,
    capacity INTEGER,
    fingerprint TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS devices (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    token_digest TEXT UNIQUE,
    created_at INTEGER NOT NULL,
    revoked_at INTEGER,
    last_received INTEGER,
    last_status TEXT
);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id INTEGER NOT NULL REFERENCES devices(id),
    delivery_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    size INTEGER NOT NULL,
    stored_at INTEGER NOT NULL,
    UNIQUE(device_id,delivery_id)
);
CREATE INDEX IF NOT EXISTS stored_order ON notifications(stored_at,id);
CREATE TABLE IF NOT EXISTS receipt_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    device_id INTEGER NOT NULL REFERENCES devices(id),
    received_at INTEGER NOT NULL,
    code INTEGER,
    notification_id INTEGER REFERENCES notifications(id) ON DELETE SET NULL
);
CREATE INDEX IF NOT EXISTS receipt_device ON receipt_log(device_id,received_at,id);
CREATE INDEX IF NOT EXISTS receipt_age ON receipt_log(received_at);
CREATE INDEX IF NOT EXISTS receipt_original ON receipt_log(notification_id);
CREATE TABLE IF NOT EXISTS rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    version INTEGER NOT NULL,
    active INTEGER NOT NULL CHECK(active IN (0,1)),
    revision INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS rule_versions (
    rule_id INTEGER NOT NULL REFERENCES rules(id),
    version INTEGER NOT NULL,
    definition TEXT NOT NULL,
    created_at INTEGER NOT NULL,
    PRIMARY KEY(rule_id,version)
);
CREATE TABLE IF NOT EXISTS jobs (
    notification_id INTEGER PRIMARY KEY REFERENCES notifications(id) ON DELETE CASCADE,
    source TEXT NOT NULL DEFAULT 'new',
    rule_versions TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL DEFAULT 'pending',
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS rule_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    notification_id INTEGER NOT NULL REFERENCES jobs(notification_id) ON DELETE CASCADE,
    rule_id INTEGER NOT NULL,
    version INTEGER NOT NULL,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    action TEXT,
    error TEXT,
    created_at INTEGER NOT NULL,
    UNIQUE(notification_id, rule_id, source, version),
    FOREIGN KEY(rule_id,version) REFERENCES rule_versions(rule_id,version)
);
CREATE TABLE IF NOT EXISTS extraction_results (
    run_id INTEGER PRIMARY KEY REFERENCES rule_runs(id) ON DELETE CASCADE,
    payload TEXT NOT NULL,
    size INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS query_history(
 id INTEGER PRIMARY KEY AUTOINCREMENT,created_at INTEGER NOT NULL,credential INTEGER NOT NULL,tool INTEGER,
 method TEXT NOT NULL,status TEXT NOT NULL,count INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS query_credentials(
 id INTEGER PRIMARY KEY AUTOINCREMENT,name TEXT NOT NULL,digest TEXT UNIQUE,created_at INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS deleted_deliveries (
    digest TEXT PRIMARY KEY,
    expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS expiry ON deleted_deliveries(expires);
"""


SCHEMA += (
    CONNECTIONS
    + """CREATE TABLE IF NOT EXISTS tool_permissions(
 tool INTEGER NOT NULL REFERENCES query_tools,credential INTEGER NOT NULL REFERENCES query_credentials,
 PRIMARY KEY(tool,credential));
"""
    + RESULTS
    + DELIVERIES
)
TRIGGERS = """CREATE TRIGGER IF NOT EXISTS immutable_version BEFORE UPDATE ON rule_versions
BEGIN SELECT RAISE(ABORT,'immutable rule'); END;
CREATE TRIGGER IF NOT EXISTS preserve_version BEFORE DELETE ON rule_versions
BEGIN SELECT RAISE(ABORT,'immutable rule'); END;
"""
ERRORS = (sqlite3.Error, psycopg.Error)
INTEGRITY_ERRORS = (sqlite3.IntegrityError, psycopg.IntegrityError)
OPERATIONAL_ERRORS = (sqlite3.OperationalError, psycopg.OperationalError)


def shared(path):
    return isinstance(path, str) and path.startswith(("postgresql://", "postgres://"))


def lock_configuration(db, *, reading=False):
    # Receipts share this lock. An edit also changes the past-selection boundary.
    if isinstance(db, postgres.Connection):
        if reading:
            db.execute("SELECT pg_advisory_xact_lock_shared(61003)")
        else:
            db.execute("SELECT pg_advisory_xact_lock(61003)")


def lock_retention(db, *, reading=False):
    if isinstance(db, postgres.Connection):
        if reading:
            db.execute("SELECT pg_advisory_xact_lock_shared(61002)")
        else:
            db.execute("SELECT pg_advisory_xact_lock(61002)")


def clock(db, local):
    """Read the authority's wall clock, including time spent waiting for locks."""
    if isinstance(db, postgres.Connection):
        return db.execute(
            "SELECT (extract(epoch FROM clock_timestamp()) * 1000000)::bigint"
        ).fetchone()[0]
    return local()


def claim_lock(db, *, delivery=False):
    if isinstance(db, postgres.Connection):
        # Do not lock recipient, rule or original rows in the delivery join.
        return " FOR UPDATE OF j SKIP LOCKED" if delivery else " FOR UPDATE SKIP LOCKED"
    return ""


def now():
    return time_ns() // 1000  # UTC microseconds


@contextmanager
def connect(path, *, write=False):
    if shared(path):
        with postgres.open_database(path) as raw:
            yield postgres.Connection(raw)
        return
    db = sqlite3.connect(path, timeout=15, isolation_level=None)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        yield db
        db.commit()
    finally:
        db.close()  # rolls back incomplete transactions


def initialize(path):
    if shared(path):
        with connect(path, write=True) as db:
            postgres.initialize(db, SCHEMA)
        return
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as db:
        db.commit()
        # SQLite can return SQLITE_BUSY immediately on simultaneous journal changes,
        # even when the connection has a busy timeout.
        deadline = monotonic() + 15
        while True:
            try:
                db.execute("PRAGMA journal_mode=WAL").fetchone()
                break
            except sqlite3.OperationalError as exc:
                if (
                    getattr(exc, "sqlite_errorcode", None) != sqlite3.SQLITE_BUSY
                    or monotonic() >= deadline
                ):
                    raise
                sleep(0.05)
        db.executescript("BEGIN IMMEDIATE;\n" + SCHEMA + TRIGGERS)
        # Earlier releases kept only successful originals. NULL means the response
        # was not logged. Repeated initialization must not duplicate these rows.
        db.execute(
            """INSERT INTO receipt_log(device_id,received_at,notification_id)
               SELECT n.device_id,n.stored_at,n.id FROM notifications n
               WHERE n.stored_at>? AND NOT EXISTS(
                   SELECT 1 FROM receipt_log l WHERE l.notification_id=n.id
                   AND (l.code IS NULL OR l.code=201))
               ORDER BY n.stored_at,n.id""",
            (now() - RECEIPT_TTL,),
        )
        db.execute("""INSERT OR IGNORE INTO activations SELECT id,revision,
            (SELECT coalesce(max(id),0) FROM notifications) FROM rules WHERE active=1""")
        # The admin and ingest services may initialize the same M2 file concurrently.
        columns = {row["name"] for row in db.execute("PRAGMA table_info(jobs)")}
        for name in ("attempts", "available_at"):
            if name not in columns:
                db.execute(f"ALTER TABLE jobs ADD COLUMN {name} INTEGER NOT NULL DEFAULT 0")
        db.execute("CREATE INDEX IF NOT EXISTS job_schedule ON jobs(status,available_at)")
        db.execute("""UPDATE jobs SET status='completed' WHERE source='new'
                      AND status='pending' AND rule_versions='[]'""")
