from notification_collector.database import connect, initialize
from notification_collector.processing import step


def test_upgrade_m2_pending_job(path):
    initialize(path)
    with connect(path, write=True) as db:
        db.execute("DROP TABLE jobs")
        db.execute("""CREATE TABLE jobs (
             notification_id INTEGER PRIMARY KEY REFERENCES notifications(id) ON DELETE CASCADE,
             source TEXT NOT NULL DEFAULT 'new',rule_versions TEXT NOT NULL DEFAULT '[]',
             status TEXT NOT NULL DEFAULT 'pending')""")
        db.execute("INSERT INTO devices(name,created_at) VALUES('M2',1)")
        db.execute("""INSERT INTO notifications(device_id,delivery_id,payload,size,stored_at)
                      VALUES(1,'a','{"delivery_id":"a","title":"x"}',31,2)""")
        db.execute("INSERT INTO jobs(notification_id) VALUES(1)")
        db.execute("UPDATE retention SET capacity=1000")
    initialize(path)
    with connect(path, write=True) as db:
        db.execute("INSERT INTO rules(version,active) VALUES(1,1)")
    initialize(path)
    assert not step(path)
    with connect(path) as db:
        assert tuple(db.execute("SELECT rule_versions,status,attempts FROM jobs").fetchone()) == (
            "[]",
            "completed",
            0,
        )
        assert db.execute("SELECT count(*) FROM notifications").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM rule_runs").fetchone()[0] == 0
        assert db.execute("SELECT capacity FROM retention").fetchone()[0] == 1000
        assert not db.execute("PRAGMA foreign_key_check").fetchall()
