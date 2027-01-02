"""Shared configuration and review of the consumers of each stable rule id."""

import json
from hashlib import sha256

SCHEMA = """
CREATE TABLE IF NOT EXISTS query_tools(
 id INTEGER PRIMARY KEY AUTOINCREMENT, rule_id INTEGER NOT NULL REFERENCES rules,
 name TEXT NOT NULL UNIQUE, description TEXT NOT NULL, fields TEXT NOT NULL,
 filter_field TEXT NOT NULL, filter_value TEXT NOT NULL,
 days INTEGER NOT NULL, max_rows INTEGER NOT NULL, active INTEGER NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS delivery_targets(
 id INTEGER PRIMARY KEY AUTOINCREMENT, rule_id INTEGER NOT NULL REFERENCES rules,
 name TEXT NOT NULL UNIQUE, fields TEXT NOT NULL, url TEXT NOT NULL, method TEXT NOT NULL,
 secret TEXT NOT NULL, originals TEXT NOT NULL, active INTEGER NOT NULL,
 revision INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS rule_reviews(
 token TEXT PRIMARY KEY, session TEXT NOT NULL REFERENCES sessions(digest) ON DELETE CASCADE,
 fingerprint TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activations(
 rule_id INTEGER PRIMARY KEY REFERENCES rules, revision INTEGER NOT NULL, boundary INTEGER NOT NULL);
"""


def impacts(db, rid, names):
    names = set(names)
    links = []
    for table, label in (("query_tools", "조회"), ("delivery_targets", "전송")):
        for row in db.execute(f"SELECT * FROM {table} WHERE rule_id=? ORDER BY id", (rid,)):
            fields = set(json.loads(row["fields"]))
            if table == "query_tools" and row["filter_field"]:
                fields.add(row["filter_field"])
            links.append(
                {
                    "table": table,
                    "label": label,
                    "id": row["id"],
                    "name": row["name"],
                    "revision": row["revision"],
                    "active": row["active"],
                    "fields": sorted(fields),
                    "missing": sorted(fields - names),
                    "originals": json.loads(row["originals"])
                    if table == "delivery_targets"
                    else [],
                }
            )
    return links


def fingerprint(rid, revision, rule, active, links):
    return sha256(
        json.dumps([rid, revision, rule, active, links], sort_keys=True).encode()
    ).hexdigest()


def applied(db, rid):
    # Capture an id boundary in the same transaction as activation. A later
    # receipt with the exact same timestamp is still outside the selection.
    row = db.execute("SELECT revision,active FROM rules WHERE id=?", (rid,)).fetchone()
    if not row["active"]:
        return "/rules"
    db.execute(
        """INSERT INTO activations
               SELECT ?,?,coalesce(max(id),0) FROM notifications WHERE true
               ON CONFLICT(rule_id) DO UPDATE SET revision=excluded.revision,boundary=excluded.boundary""",
        (rid, row["revision"]),
    )
    return f"/rules?applied={rid}&revision={row['revision']}"


def rule_options(db):
    return [
        (r[0], json.loads(r[1]))
        for r in db.execute("""SELECT r.id,v.definition FROM rules r
             JOIN rule_versions v ON v.rule_id=r.id AND v.version=r.version ORDER BY r.id""")
    ]


def valid_fields(db, rid, fields):
    rule = dict(rule_options(db)).get(rid)
    if not rule:
        return False
    from .rule_engine import execute

    return bool(fields) and set(fields) <= set(execute(rule).get("names", []))


def split(value):
    return list(dict.fromkeys(x.strip() for x in value.split(",") if x.strip()))
