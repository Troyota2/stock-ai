"""Stock-AI dashboard API + static page. Runs behind Nginx + Cloudflare Access.

Run locally:  venv/bin/uvicorn dashboard.app:app --port 3060
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import config
import db
from dashboard import portfolio, prices
from pipeline.fetch_prices import MARKET_TZ

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Stock-AI", docs_url=None, redoc_url=None)
DB_PATH = config.DB_PATH                         # tests swap this for a temp file


@contextmanager
def conn():
    """Open, commit on success / roll back on error, and always close."""
    c = db.get_conn(DB_PATH)
    try:
        with c:
            yield c
    finally:
        c.close()


@app.on_event("startup")
def _startup():
    db.init_db(DB_PATH)


def _tax_rates(c):
    s = {r["key"]: float(r["value"]) for r in c.execute("SELECT key, value FROM settings")}
    return s["st_tax_rate"], s["lt_tax_rate"]


# ---------------- alerts ----------------

@app.get("/api/alerts")
def list_alerts(classification: Optional[str] = None, limit: int = 100):
    with conn() as c:
        sql, args = "SELECT * FROM alerts", []
        if classification:
            sql, args = sql + " WHERE classification = ?", [classification]
        rows = [dict(r) for r in c.execute(sql + " ORDER BY run_date DESC, drop_pct ASC LIMIT ?", args + [limit])]
        for r in rows:
            r["key_urls"] = json.loads(r["key_urls"] or "[]")
            r["names"] = config.WATCHLIST.get(r["ticker"], [])
            r["tier"] = config.tier(r["ticker"])
            r["articles"] = [dict(a) for a in c.execute(
                "SELECT headline, source, url, published_at FROM articles WHERE alert_id = ? ORDER BY published_at DESC",
                (r["id"],))]
    return rows


def build_claude_prompt(alert, articles):
    """BLIND second opinion: deliberately leaves out Gemini's verdict so Claude
    can't be anchored by it. Compare the two yourself."""
    names = ", ".join(config.WATCHLIST.get(alert["ticker"], [])) or alert["ticker"]
    lines = [
        f"{alert['ticker']} ({names}) closed at {alert['price']:.2f} on {alert['run_date']}, "
        f"down {abs(alert['drop_pct']):.2f}% from {alert['prev_close']:.2f}.",
        "",
        "Company health: "
        f"P/E {alert['pe'] if alert['pe'] is not None else 'n/a'}, "
        f"revenue growth YoY {str(alert['revenue_growth']) + '%' if alert['revenue_growth'] is not None else 'n/a'}, "
        f"debt/equity {alert['debt_to_equity'] if alert['debt_to_equity'] is not None else 'n/a'}, "
        f"market cap {'$' + format(alert['market_cap'], ',.0f') + 'M' if alert['market_cap'] is not None else 'n/a'}.",
        "",
        f"Recent news ({len(articles)} articles):" if articles else "No company-specific news was found.",
    ]
    for a in articles:
        lines.append(f"- [{a['published_at']}] {a['source']}: {a['headline']}\n  {a['url']}")
    lines += [
        "",
        "Please read the articles above (and search for anything newer), then tell me:",
        "1. Is this drop mainly an emotional/PR overreaction (exec drama, rumors, viral controversy, "
        "valuation-only downgrades) or a reaction to real damage to the business (misses, weak guidance, "
        "lost customers, regulation that hits revenue, downgrades citing business problems)?",
        "2. How confident are you, and what's the strongest argument for the other side?",
        "3. What would change your mind?",
        "This is for a paper-trading research project, not financial advice.",
    ]
    return "\n".join(lines)


@app.get("/api/alerts/{alert_id}/prompt", response_class=PlainTextResponse)
def alert_prompt(alert_id: int):
    with conn() as c:
        a = db.get_alert(c, alert_id)
        if not a:
            raise HTTPException(404, "alert not found")
        arts = c.execute("SELECT * FROM articles WHERE alert_id = ? ORDER BY published_at DESC", (alert_id,)).fetchall()
    return build_claude_prompt(a, arts)


# ---------------- accounts ----------------

class NewAccount(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    starting_cash: float = Field(gt=0, le=10_000_000)


def _account_or_404(c, account_id):
    a = c.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not a:
        raise HTTPException(404, "account not found")
    return a


def _trades(c, account_id):
    return [dict(t) for t in c.execute(
        "SELECT * FROM paper_trades WHERE account_id = ? ORDER BY entry_date DESC, id DESC", (account_id,))]


@app.get("/api/accounts")
def list_accounts():
    with conn() as c:
        st, lt = _tax_rates(c)
        return [{**dict(a), "summary": portfolio.account_summary(a, _trades(c, a["id"]), st, lt)}
                for a in c.execute("SELECT * FROM accounts ORDER BY is_bot, id")]


@app.post("/api/accounts", status_code=201)
def create_account(body: NewAccount):
    with conn() as c:
        try:
            cur = c.execute("INSERT INTO accounts (name, starting_cash) VALUES (?, ?)",
                            (body.name.strip(), body.starting_cash))
        except sqlite3.IntegrityError:
            raise HTTPException(409, "an account with that name already exists")
        return {"id": cur.lastrowid}


@app.get("/api/accounts/{account_id}/trades")
def account_trades(account_id: int):
    with conn() as c:
        _account_or_404(c, account_id)
        return [{**t, **portfolio.trade_stats(t)} for t in _trades(c, account_id)]


def _rule_text(a):
    if not a["is_bot"]:
        return "Your manual trades"
    if a["require_class"] is None:
        return "Buys every drop (ignores Gemini)"
    return f"Buys {a['require_class']} \u2265 {a['min_confidence']:.0%} confidence"


def _tier_breakdown(trades):
    """Closed-trade results split by watchlist tier (core 25 vs extended 75)."""
    out = {}
    for t in trades:
        if t["exit_price"] is None:
            continue
        b = out.setdefault(config.tier(t["ticker"]), {"trades": 0, "wins": 0, "pct_sum": 0.0})
        pct = (t["exit_price"] / t["entry_price"] - 1) * 100
        b["trades"] += 1
        b["wins"] += pct > 0
        b["pct_sum"] += pct
    return {k: {"trades": v["trades"], "win_rate": round(v["wins"] / v["trades"] * 100, 1),
                "avg_trade_pct": round(v["pct_sum"] / v["trades"], 2)} for k, v in out.items()}


@app.get("/api/performance")
def performance():
    """The experiment table: % growth per account, plus SPY over the same days.
    Uses saved daily snapshots only (no API calls on page load)."""
    out = []
    with conn() as c:
        for a in c.execute("SELECT * FROM accounts ORDER BY is_bot DESC, id"):
            snaps = [dict(r) for r in c.execute(
                "SELECT snap_date, total_value, spy_price FROM account_snapshots WHERE account_id = ? ORDER BY snap_date",
                (a["id"],))]
            s = portfolio.account_summary(a, _trades(c, a["id"]), 0, 0)
            first, last = (snaps[0], snaps[-1]) if snaps else (None, None)
            spy_pct = None
            if first and first["spy_price"] and last["spy_price"]:
                spy_pct = round((last["spy_price"] / first["spy_price"] - 1) * 100, 2)
            acct_pct = round((last["total_value"] / a["starting_cash"] - 1) * 100, 2) if last else 0.0
            out.append({
                "id": a["id"], "name": a["name"], "is_bot": bool(a["is_bot"]),
                "rule": _rule_text(a),
                "value": last["total_value"] if last else a["starting_cash"],
                "account_pct": acct_pct,
                "avg_trade_pct": s["avg_trade_pct"],
                "trades": s["closed_count"], "open": s["open_count"], "win_rate": s["win_rate"],
                "spy_pct_same_period": spy_pct,
                "beat_spy": None if spy_pct is None else round(acct_pct - spy_pct, 2),
                "since": first["snap_date"] if first else None,
                "by_tier": _tier_breakdown(_trades(c, a["id"])),
                "history": [{"date": x["snap_date"],
                             "pct": round((x["total_value"] / a["starting_cash"] - 1) * 100, 2),
                             "spy_pct": round((x["spy_price"] / first["spy_price"] - 1) * 100, 2)
                                        if first["spy_price"] and x["spy_price"] else None}
                            for x in snaps],
            })
    return out


# ---------------- trades ----------------

class NewTrade(BaseModel):
    account_id: int
    ticker: str = Field(min_length=1, max_length=10)
    amount: float = Field(gt=0)                   # dollars to invest (fractional shares)
    entry_date: Optional[str] = None              # default: today
    entry_price: Optional[float] = Field(default=None, gt=0)   # override auto-fill
    alert_id: Optional[int] = None
    notes: Optional[str] = Field(default=None, max_length=500)


class CloseTrade(BaseModel):
    exit_date: Optional[str] = None
    exit_price: Optional[float] = Field(default=None, gt=0)


def _today():
    return datetime.now(MARKET_TZ).date().isoformat()


def _price(ticker, on_date, override=None):
    if override:
        return on_date, override
    try:
        return prices.close_on(ticker, on_date)
    except (ValueError, OSError) as e:
        raise HTTPException(502, f"couldn't auto-fill {ticker} price for {on_date} ({e}); enter it manually")


def _spy(on_date):
    try:
        return prices.close_on("SPY", on_date)[1]
    except (ValueError, OSError):
        return None                               # SPY comparison just shows n/a


@app.post("/api/trades", status_code=201)
def open_trade(body: NewTrade):
    ticker = body.ticker.strip().upper()
    entry_date = body.entry_date or _today()
    with conn() as c:
        acct = _account_or_404(c, body.account_id)
        st, lt = _tax_rates(c)
        cash = portfolio.account_summary(acct, _trades(c, acct["id"]), st, lt)["cash"]
        if body.amount > cash + 0.005:
            raise HTTPException(400, f"not enough cash: ${cash:,.2f} available")
        entry_date, price = _price(ticker, entry_date, body.entry_price)
        shares = round(body.amount / price, 6)
        cur = c.execute(
            """INSERT INTO paper_trades (account_id, alert_id, ticker, shares, entry_date, entry_price, spy_entry, notes)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (acct["id"], body.alert_id, ticker, shares, entry_date, price, _spy(entry_date), body.notes))
        return {"id": cur.lastrowid, "shares": shares, "entry_price": price, "entry_date": entry_date}


@app.post("/api/trades/{trade_id}/close")
def close_trade(trade_id: int, body: CloseTrade):
    with conn() as c:
        t = c.execute("SELECT * FROM paper_trades WHERE id = ?", (trade_id,)).fetchone()
        if not t:
            raise HTTPException(404, "trade not found")
        if t["exit_price"] is not None:
            raise HTTPException(400, "trade already closed")
        exit_date = body.exit_date or _today()
        if exit_date < t["entry_date"]:
            raise HTTPException(400, "exit date is before entry date")
        exit_date, price = _price(t["ticker"], exit_date, body.exit_price)
        c.execute("UPDATE paper_trades SET exit_date = ?, exit_price = ?, spy_exit = ? WHERE id = ?",
                  (exit_date, price, _spy(exit_date), trade_id))
        return {"exit_price": price, "exit_date": exit_date}


@app.delete("/api/trades/{trade_id}")
def delete_trade(trade_id: int):
    with conn() as c:
        if not c.execute("DELETE FROM paper_trades WHERE id = ?", (trade_id,)).rowcount:
            raise HTTPException(404, "trade not found")
    return {"ok": True}


# ---------------- settings ----------------

class Settings(BaseModel):
    st_tax_rate: float = Field(ge=0, le=0.7)
    lt_tax_rate: float = Field(ge=0, le=0.7)


@app.get("/api/status")
def status():
    """Header info: last pipeline run (latest snapshot date) and counts."""
    with conn() as c:
        last = c.execute("SELECT MAX(snap_date) FROM account_snapshots").fetchone()[0]
        n_alerts = c.execute("SELECT COUNT(*) FROM alerts").fetchone()[0]
    return {"last_run": last, "alerts": n_alerts, "watchlist": len(config.WATCHLIST)}


@app.get("/api/settings")
def get_settings():
    with conn() as c:
        st, lt = _tax_rates(c)
    return {"st_tax_rate": st, "lt_tax_rate": lt}


@app.put("/api/settings")
def put_settings(body: Settings):
    with conn() as c:
        for k, v in body.model_dump().items():
            c.execute("UPDATE settings SET value = ? WHERE key = ?", (str(v), k))
    return body


# ---------------- page ----------------

@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")

app.mount("/static", StaticFiles(directory=STATIC), name="static")
