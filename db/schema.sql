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

-- Fake-money accounts (yours, plus later the strategy bot's).
CREATE TABLE IF NOT EXISTS accounts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT    NOT NULL UNIQUE,
    starting_cash   REAL    NOT NULL CHECK (starting_cash > 0),
    is_bot          INTEGER NOT NULL DEFAULT 0,
    take_profit_pct REAL,                      -- exit rules: sell at +X%
    stop_loss_pct   REAL,                      -- ...or at -Y%
    max_hold_days   INTEGER,                   -- ...or after N days
    require_class   TEXT,                      -- bots: only buy this verdict (NULL = any drop)
    min_confidence  REAL,                      -- bots: and at least this confidence
    trade_size      REAL,                      -- bots: dollars per trade
    created_at      TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Simple key/value settings (tax rates etc).
CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- Paper trades. alert_id is optional: manual trades have none.
CREATE TABLE IF NOT EXISTS paper_trades (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    alert_id     INTEGER REFERENCES alerts (id) ON DELETE SET NULL,
    account_id   INTEGER REFERENCES accounts (id) ON DELETE CASCADE,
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

-- Bot buy orders waiting to be filled. A bot decides at 5 AM but can't buy at
-- yesterday's close (that would be lookahead bias), so the order fills at the
-- NEXT trading day's close, recorded by the following morning's run.
CREATE TABLE IF NOT EXISTS bot_orders (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    alert_id    INTEGER REFERENCES alerts (id) ON DELETE SET NULL,
    ticker      TEXT    NOT NULL,
    amount      REAL    NOT NULL,
    signal_date TEXT    NOT NULL,              -- trading day of the drop
    status      TEXT    NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'filled', 'skipped')),
    created_at  TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- One row per account per trading day: value over time for the % table/chart.
CREATE TABLE IF NOT EXISTS account_snapshots (
    account_id      INTEGER NOT NULL REFERENCES accounts (id) ON DELETE CASCADE,
    snap_date       TEXT    NOT NULL,
    cash            REAL    NOT NULL,
    positions_value REAL    NOT NULL,
    total_value     REAL    NOT NULL,
    spy_price       REAL,
    PRIMARY KEY (account_id, snap_date)
);
