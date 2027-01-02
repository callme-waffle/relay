"""Read-only summaries for the authenticated Relay home page."""

from datetime import UTC, datetime

from .database import connect, now

# Rolling windows. Each label is the start of the interval in UTC.
PERIODS = {"1h": (60, 60), "24h": (24, 3600), "7d": (7, 86400)}


def failure_rate(db, instant, period):
    count, seconds = PERIODS[period]
    width = seconds * 1_000_000
    start = instant - count * width
    rows = db.execute(
        """SELECT (? - created_at) / ? AS age,
                  count(*) AS total, count(*) FILTER(WHERE status='failed') AS failures
           FROM delivery_attempts
           WHERE created_at > ? AND created_at <= ? AND status IN ('success','failed')
           GROUP BY age""",
        (instant, width, start, instant),
    )
    buckets = [[0, 0] for _ in range(count)]
    for age, total, failures in rows:
        buckets[count - 1 - age] = [total, failures]
    labels = [
        datetime.fromtimestamp((start + i * width) / 1_000_000, UTC).strftime(
            "%m/%d %H:%M" if period == "7d" else "%H:%M"
        )
        for i in range(count)
    ]
    return {
        "period": period,
        "buckets": buckets,
        "labels": labels,
        "total": sum(n for n, _ in buckets),
        "failed": sum(n for _, n in buckets),
    }


def overview(path, period):
    with connect(path) as db:
        instant = now()
        apps, stored = db.execute(
            """SELECT count(DISTINCT nullif(json_extract(payload,'$.app'),'')), count(*)
               FROM notifications"""
        ).fetchone()
        rules, active = db.execute(
            "SELECT count(*),count(*) FILTER(WHERE active=1) FROM rules"
        ).fetchone()
        tools = db.execute("SELECT count(*) FROM query_tools").fetchone()[0]
        platforms = db.execute(
            """SELECT c.id,c.name,count(t.id) AS allowed
               FROM query_credentials c
               LEFT JOIN tool_permissions p ON p.credential=c.id
               LEFT JOIN query_tools t ON t.id=p.tool AND t.active=1
               WHERE c.digest IS NOT NULL GROUP BY c.id ORDER BY allowed DESC,c.id"""
        ).fetchall()
        recent = db.execute(
            """SELECT j.id,j.notification_id,j.status,j.updated,t.name AS destination,
                      json_extract(n.payload,'$.app') AS app,
                      json_extract(v.definition,'$.name') AS flow
               FROM delivery_jobs j JOIN delivery_targets t ON t.id=j.target
               JOIN notifications n ON n.id=j.notification_id
               LEFT JOIN rule_runs r ON r.id=j.run_id
               LEFT JOIN rule_versions v ON v.rule_id=r.rule_id AND v.version=r.version
               ORDER BY j.updated DESC,j.id DESC LIMIT 5"""
        ).fetchall()
        return {
            "apps": apps,
            "stored": stored,
            "rules": rules,
            "active": active,
            "tools": tools,
            "allowed": sum(p["allowed"] > 0 for p in platforms),
            "platforms": platforms,
            "recent": recent,
            "instant": instant,
            "chart": failure_rate(db, instant, period if period in PERIODS else "1h"),
        }
