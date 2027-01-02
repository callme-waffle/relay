"""A failed attempt never replaces a previously selected success or non-match."""

SCHEMA = """
CREATE TABLE IF NOT EXISTS past_previews(
 session TEXT NOT NULL REFERENCES sessions(digest) ON DELETE CASCADE,
 token TEXT PRIMARY KEY, rule_id INTEGER NOT NULL, revision INTEGER NOT NULL,
 selection TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS reprocess_batches(
 id INTEGER PRIMARY KEY AUTOINCREMENT, rule_id INTEGER NOT NULL, version INTEGER NOT NULL,
 total INTEGER NOT NULL, created_at INTEGER NOT NULL,
 FOREIGN KEY(rule_id,version) REFERENCES rule_versions(rule_id,version));
CREATE TABLE IF NOT EXISTS reprocess_items(
 batch INTEGER NOT NULL REFERENCES reprocess_batches, notification_id INTEGER NOT NULL
 REFERENCES notifications ON DELETE CASCADE, status TEXT NOT NULL DEFAULT 'pending',
 error TEXT, payload TEXT, size INTEGER NOT NULL DEFAULT 0,
 attempts INTEGER NOT NULL DEFAULT 0, available_at INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(batch,notification_id));
CREATE INDEX IF NOT EXISTS past_notification ON reprocess_items(notification_id,batch);
CREATE INDEX IF NOT EXISTS past_due ON reprocess_items(status,available_at);
CREATE VIEW IF NOT EXISTS current_results AS
 WITH choices AS (
 SELECT r.notification_id,r.rule_id,r.version,r.status,e.payload,0 AS batch
 FROM rule_runs r LEFT JOIN extraction_results e ON e.run_id=r.id WHERE r.source='new'
 UNION ALL
 SELECT i.notification_id,b.rule_id,b.version,i.status,i.payload,b.id
 FROM reprocess_items i JOIN reprocess_batches b ON b.id=i.batch
 WHERE i.status IN ('success','unmatched'))
 SELECT * FROM (SELECT *,row_number() OVER (
 PARTITION BY notification_id,rule_id ORDER BY version DESC,batch DESC) AS priority FROM choices) ranked
 WHERE priority=1;
"""
