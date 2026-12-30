"""Offline Relay database transfer. Run in the query container, with services stopped."""

import argparse
import os
import shutil
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory


def check(db):
    if db.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
        raise ValueError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone() is not None:
        raise ValueError("Broken references")
    if not db.execute("SELECT 1 FROM settings WHERE name='admin'").fetchone():
        raise ValueError("Missing Relay administrator")
    db.execute("SELECT n.id FROM notifications n JOIN jobs j ON j.notification_id=n.id LIMIT 0")


def backup(path, output):
    with TemporaryDirectory() as temp:
        snapshot = Path(temp) / "snapshot"
        with (
            closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as src,
            closing(sqlite3.connect(snapshot)) as dst,
        ):
            src.backup(dst)
            check(dst)
        with snapshot.open("rb") as stream:
            shutil.copyfileobj(stream, output)


def restore(path, source):
    if any(path.parent.iterdir()):
        raise FileExistsError("Restore requires an empty Relay volume")
    with TemporaryDirectory(dir=path.parent) as temp:
        snapshot = Path(temp) / "snapshot"
        with snapshot.open("xb") as stream:
            shutil.copyfileobj(source, stream)
        with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro", uri=True)) as db:
            check(db)
        # Publish only a verified file, without replacing an existing database.
        os.link(snapshot, path)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["backup", "restore"])
    args = parser.parse_args()
    os.umask(0o077)
    database = Path(os.environ["COLLECTOR_DB"]).resolve()
    if args.action == "backup":
        if sys.stdout.isatty():
            parser.error("Redirect output to a private file")
        backup(database, sys.stdout.buffer)
    else:
        restore(database, sys.stdin.buffer)
