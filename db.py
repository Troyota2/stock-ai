"""Shared SQLite helper. Always use get_conn() so foreign keys are enforced."""
import json
import sqlite3

import config


def get_conn(path=config.DB_PATH):
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row          # rows act like dicts
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


# Columns added after the first version of the schema. CREATE TABLE IF NOT
# EXISTS won't add them to a DB that already exists, so we ALTER them in.
MIGRATIONS = {
    "alerts": {"catalyst": "TEXT", "key_urls": "TEXT"},
}


def init_db(path=config.DB_PATH):
    with get_conn(path) as conn:
        conn.executescript(config.SCHEMA_PATH.read_text())
        for table, cols in MIGRATIONS.items():
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            for col, coltype in cols.items():
                if col not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {coltype}")


if __name__ == "__main__":
    init_db()
    print(f"Initialized {config.DB_PATH}")


def save_alert(conn, quote):
    """Insert a flagged drop; return its alert id.
    If this ticker+date already exists (cron re-run), reuse the existing row."""
    conn.execute(
        """INSERT INTO alerts (ticker, run_date, prev_close, price, drop_pct)
           VALUES (:ticker, :run_date, :prev_close, :price, :drop_pct)
           ON CONFLICT (ticker, run_date) DO NOTHING""",
        quote,
    )
    row = conn.execute(
        "SELECT id FROM alerts WHERE ticker = ? AND run_date = ?",
        (quote["ticker"], quote["run_date"]),
    ).fetchone()
    return row["id"]


def save_articles(conn, alert_id, articles):
    """Insert articles for an alert; duplicates (same URL) are skipped.
    Returns how many were actually new."""
    before = conn.total_changes
    conn.executemany(
        """INSERT OR IGNORE INTO articles
               (alert_id, headline, source, url, published_at, summary)
           VALUES (?, ?, ?, ?, ?, ?)""",
        [(alert_id, a["headline"], a["source"], a["url"], a["published_at"], a["summary"])
         for a in articles],
    )
    return conn.total_changes - before


def save_metrics(conn, alert_id, m):
    conn.execute(
        """UPDATE alerts SET pe = ?, revenue_growth = ?, debt_to_equity = ?, market_cap = ?
           WHERE id = ?""",
        (m.get("pe"), m.get("revenue_growth"), m.get("debt_to_equity"), m.get("market_cap"), alert_id),
    )


def save_classification(conn, alert_id, result):
    conn.execute(
        """UPDATE alerts SET classification = ?, confidence = ?, catalyst = ?,
                             reasoning = ?, key_urls = ?
           WHERE id = ?""",
        (result["classification"], result["confidence"], result["catalyst"],
         result["reasoning"], json.dumps(result["key_urls"]), alert_id),
    )


def get_alert(conn, alert_id):
    return conn.execute("SELECT * FROM alerts WHERE id = ?", (alert_id,)).fetchone()


def mark_notified(conn, alert_id):
    conn.execute("UPDATE alerts SET notified = 1 WHERE id = ?", (alert_id,))
