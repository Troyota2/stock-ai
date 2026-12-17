"""Step 5: the paper-trading experiment. Runs once a day inside run_daily.

Order each morning (all prices are closing prices from Finnhub /quote):
  1. fill_pending   - yesterday's bot orders fill at the newest close
  2. check_exits    - sell bot positions that hit +TP% / -SL% / max days;
                      for YOUR accounts, only report a signal (you decide)
  3. place_orders   - bots queue buys for today's alerts that match their rule
  4. snapshot       - record every account's value for the % table
"""
from datetime import date

from dashboard import portfolio


def _days_between(a, b):
    return (date.fromisoformat(b) - date.fromisoformat(a)).days


def _cash(conn, acct):
    trades = [dict(t) for t in conn.execute("SELECT * FROM paper_trades WHERE account_id = ?", (acct["id"],))]
    return portfolio.account_summary(acct, trades, 0, 0)["cash"]


def fill_pending(conn, quotes, spy_price, log=print):
    """quotes: {ticker: quote dict}. An order fills only once a NEW trading day
    (after the signal day) has closed; otherwise it waits (e.g. holidays)."""
    events = []
    for o in conn.execute("SELECT * FROM bot_orders WHERE status = 'pending'").fetchall():
        q = quotes.get(o["ticker"])
        if not q or q["run_date"] <= o["signal_date"]:
            continue
        acct = conn.execute("SELECT * FROM accounts WHERE id = ?", (o["account_id"],)).fetchone()
        if _cash(conn, acct) < o["amount"] - 0.005:
            conn.execute("UPDATE bot_orders SET status = 'skipped' WHERE id = ?", (o["id"],))
            log(f"  {acct['name']}: skipped {o['ticker']} (not enough cash)")
            continue
        shares = round(o["amount"] / q["price"], 6)
        conn.execute(
            """INSERT INTO paper_trades (account_id, alert_id, ticker, shares, entry_date, entry_price, spy_entry, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, 'bot')""",
            (acct["id"], o["alert_id"], o["ticker"], shares, q["run_date"], q["price"], spy_price))
        conn.execute("UPDATE bot_orders SET status = 'filled' WHERE id = ?", (o["id"],))
        events.append(f"{acct['name']} bought ${o['amount']:,.0f} {o['ticker']} @ {q['price']:.2f}")
    return events


def exit_reason(acct, trade, q):
    """Which exit rule (if any) this position hits at quote q."""
    if q["run_date"] <= trade["entry_date"]:
        return None                                  # bought on this close; check tomorrow
    pct = (q["price"] / trade["entry_price"] - 1) * 100
    if acct["take_profit_pct"] is not None and pct >= acct["take_profit_pct"]:
        return f"take profit {pct:+.1f}%"
    if acct["stop_loss_pct"] is not None and pct <= -acct["stop_loss_pct"]:
        return f"stop loss {pct:+.1f}%"
    if acct["max_hold_days"] is not None and _days_between(trade["entry_date"], q["run_date"]) >= acct["max_hold_days"]:
        return f"time limit {pct:+.1f}%"
    return None


def check_exits(conn, quotes, spy_price, get_quote=None, log=print):
    """Bots sell automatically; your accounts just get a heads-up."""
    events = []
    rows = conn.execute(
        """SELECT t.*, a.name AS acct_name, a.is_bot FROM paper_trades t
           JOIN accounts a ON a.id = t.account_id WHERE t.exit_price IS NULL""").fetchall()
    for t in rows:
        q = quotes.get(t["ticker"])
        if q is None and get_quote:                  # manual trade outside the watchlist
            try:
                q = quotes[t["ticker"]] = get_quote(t["ticker"])
            except (ValueError, OSError):
                continue
        if q is None:
            continue
        acct = conn.execute("SELECT * FROM accounts WHERE id = ?", (t["account_id"],)).fetchone()
        reason = exit_reason(acct, t, q)
        if not reason:
            continue
        if t["is_bot"]:
            conn.execute("UPDATE paper_trades SET exit_date = ?, exit_price = ?, spy_exit = ? WHERE id = ?",
                         (q["run_date"], q["price"], spy_price, t["id"]))
            events.append(f"{t['acct_name']} sold {t['ticker']} ({reason})")
        elif not t["signal_sent"]:                   # tell you once, not every morning
            conn.execute("UPDATE paper_trades SET signal_sent = 1 WHERE id = ?", (t["id"],))
            events.append(f"Your {t['ticker']} in {t['acct_name']} hit {reason}, consider selling")
    return events


def wants(acct, result):
    """Does this bot's buy rule match this alert's verdict?"""
    if acct["require_class"] is None:
        return True                                  # Control: every drop
    return (result is not None and result["classification"] == acct["require_class"]
            and result["confidence"] >= (acct["min_confidence"] or 0))


def place_orders(conn, alerts, log=print):
    """alerts: list of (alert_id, quote, result). Queue buys; fills tomorrow."""
    events = []
    for acct in conn.execute("SELECT * FROM accounts WHERE is_bot = 1").fetchall():
        for alert_id, q, result in alerts:
            if not wants(acct, result):
                continue
            busy = conn.execute(
                """SELECT 1 FROM paper_trades WHERE account_id = ? AND ticker = ? AND exit_price IS NULL
                   UNION SELECT 1 FROM bot_orders WHERE account_id = ? AND ticker = ? AND status = 'pending'""",
                (acct["id"], q["ticker"], acct["id"], q["ticker"])).fetchone()
            dup = conn.execute("SELECT 1 FROM bot_orders WHERE account_id = ? AND alert_id = ?",
                               (acct["id"], alert_id)).fetchone()
            if busy or dup:
                continue                             # already holding / already ordered
            conn.execute("INSERT INTO bot_orders (account_id, alert_id, ticker, amount, signal_date) VALUES (?, ?, ?, ?, ?)",
                         (acct["id"], alert_id, q["ticker"], acct["trade_size"], q["run_date"]))
            events.append(f"{acct['name']} will buy {q['ticker']} at today's close")
    return events


def snapshot(conn, quotes, spy_price, snap_date):
    """Value every account at the latest closes (open positions marked to market)."""
    for acct in conn.execute("SELECT * FROM accounts").fetchall():
        trades = [dict(t) for t in conn.execute("SELECT * FROM paper_trades WHERE account_id = ?", (acct["id"],))]
        cash = portfolio.account_summary(acct, trades, 0, 0)["cash"]
        positions = 0.0
        for t in trades:
            if t["exit_price"] is None:
                q = quotes.get(t["ticker"])
                positions += t["shares"] * (q["price"] if q else t["entry_price"])
        conn.execute(
            """INSERT OR REPLACE INTO account_snapshots (account_id, snap_date, cash, positions_value, total_value, spy_price)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (acct["id"], snap_date, round(cash, 2), round(positions, 2), round(cash + positions, 2), spy_price))


def run_bots(conn, quotes, spy_price, alerts, get_quote=None, log=print):
    """Whole daily step. Returns event lines for the 5:30 summary."""
    events = fill_pending(conn, quotes, spy_price, log)
    events += check_exits(conn, quotes, spy_price, get_quote, log)
    events += place_orders(conn, alerts, log)
    snap_date = next(iter(quotes.values()))["run_date"] if quotes else date.today().isoformat()
    snapshot(conn, quotes, spy_price, snap_date)
    conn.commit()
    return events
