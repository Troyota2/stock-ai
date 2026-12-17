-- Stock-AI schema. Safe to re-run (IF NOT EXISTS everywhere).
-- NOTE: SQLite ignores foreign keys unless each connection runs
-- PRAGMA foreign_keys = ON (db.py handles this).

PRAGMA foreign_keys = ON;

-- One row per flagged drop: price data, health metrics, Gemini verdict.
CREATE TABLE IF NOT EXISTS alerts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker          TEXT    NOT NULL,
    run_date        TEXT    NOT NULL,          -- 'YYYY-MM-DD'
    prev_close      REAL    NOT NULL,
    price           REAL    NOT NULL,
    drop_pct        REAL    NOT NULL,          -- negative, e.g. -5.2
    volume_ratio    REAL,                      -- day volume / 20-day avg
    pe              REAL,
    revenue_growth  REAL,
    debt_to_equity  REAL,
    market_cap      REAL,
    classification  TEXT CHECK (classification IN ('PR_NOISE', 'FUNDAMENTAL', 'UNCLEAR')),
    confidence      REAL,                      -- 0.0 to 1.0
    catalyst        TEXT,                      -- one line: what caused the drop
    reasoning       TEXT,
    key_urls        TEXT,                      -- JSON list of article URLs Gemini used
    notified        INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT    NOT NULL DEFAULT (datetime('now')),
    UNIQUE (ticker, run_date)
);
CREATE INDEX IF NOT EXISTS idx_alerts_run_date ON alerts (run_date);

-- News articles behind each alert (feeds the "Copy Prompt for Claude" button).
CREATE TABLE IF NOT EXISTS articles (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id      INTEGER NOT NULL REFERENCES alerts (id) ON DELETE CASCADE,
    headline      TEXT    NOT NULL,
    source        TEXT,
    url           TEXT    NOT NULL,
    published_at  TEXT,
    summary       TEXT,
    UNIQUE (alert_id, url)
);

-- Paper trades. alert_id is optional: manual trades have none.
CREATE TABLE IF NOT EXISTS paper_trades (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id     INTEGER REFERENCES alerts (id) ON DELETE SET NULL,
    ticker       TEXT    NOT NULL,
    shares       REAL    NOT NULL DEFAULT 1,
    entry_date   TEXT    NOT NULL,
    entry_price  REAL    NOT NULL,
    exit_date    TEXT,                         -- NULL = still open
    exit_price   REAL,
    spy_entry    REAL,                         -- SPY close on entry_date
    spy_exit     REAL,                         -- SPY close on exit_date
    notes        TEXT,
    created_at   TEXT    NOT NULL DEFAULT (datetime('now'))
);
