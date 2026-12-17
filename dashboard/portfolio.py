"""Fake-money account math: cash, P/L, win rate, vs SPY, and estimated taxes.

Kept free of web/DB code so it can be unit-tested directly.

Tax model (simplified on purpose, clearly labeled as an estimate):
  - long-term = held MORE than 1 year, else short-term
  - per calendar year (by exit date): net short-term and long-term separately,
    then a net loss in one bucket offsets gains in the other
  - a net loss for the year means $0 tax (ignores the $3k deduction and
    carryforwards)
"""
from collections import defaultdict
from datetime import date


def _d(s):
    return date.fromisoformat(s) if isinstance(s, str) else s


def is_long_term(entry_date, exit_date):
    e, x = _d(entry_date), _d(exit_date)
    try:
        anniversary = e.replace(year=e.year + 1)
    except ValueError:                          # Feb 29 -> Mar 1
        anniversary = date(e.year + 1, 3, 1)
    return x > anniversary


def trade_stats(t):
    """Per-trade numbers. `t` needs shares, entry_price, and exit_price/exit_date if closed."""
    cost = t["shares"] * t["entry_price"]
    out = {"cost": round(cost, 2), "closed": t.get("exit_price") is not None}
    if out["closed"]:
        proceeds = t["shares"] * t["exit_price"]
        out["pl"] = round(proceeds - cost, 2)
        out["pl_pct"] = round((t["exit_price"] / t["entry_price"] - 1) * 100, 2)
        out["term"] = "long" if is_long_term(t["entry_date"], t["exit_date"]) else "short"
        if t.get("spy_entry") and t.get("spy_exit"):
            spy_pct = (t["spy_exit"] / t["spy_entry"] - 1) * 100
            out["spy_pct"] = round(spy_pct, 2)
            out["spy_pl"] = round(cost * spy_pct / 100, 2)   # same money in SPY
    return out


def estimate_taxes(closed_trades, st_rate, lt_rate):
    """Returns {year: {"st_net", "lt_net", "tax"}} and the total tax."""
    buckets = defaultdict(lambda: {"st": 0.0, "lt": 0.0})
    for t in closed_trades:
        s = trade_stats(t)
        buckets[_d(t["exit_date"]).year][s["term"][:1] + "t"] += s["pl"]
    years, total = {}, 0.0
    for year, b in sorted(buckets.items()):
        st, lt = b["st"], b["lt"]
        if st < 0 < lt:                 # short-term loss offsets long-term gain
            lt, st = max(0.0, lt + st), 0.0
        elif lt < 0 < st:               # long-term loss offsets short-term gain
            st, lt = max(0.0, st + lt), 0.0
        tax = max(0.0, st) * st_rate + max(0.0, lt) * lt_rate
        years[year] = {"st_net": round(b["st"], 2), "lt_net": round(b["lt"], 2), "tax": round(tax, 2)}
        total += tax
    return years, round(total, 2)


def account_summary(account, trades, st_rate, lt_rate):
    """Everything the dashboard's stat cards need for one account."""
    cash = account["starting_cash"]
    open_cost, closed, wins, trade_pcts = 0.0, [], 0, []
    realized = spy_pl = 0.0
    for t in trades:
        s = trade_stats(t)
        cash -= s["cost"]
        if s["closed"]:
            cash += s["cost"] + s["pl"]
            realized += s["pl"]
            wins += s["pl"] > 0
            trade_pcts.append(s["pl_pct"])
            closed.append(t)
            spy_pl += s.get("spy_pl", 0.0)
        else:
            open_cost += s["cost"]
    tax_years, tax_total = estimate_taxes(closed, st_rate, lt_rate)
    return {
        "cash": round(cash, 2),
        "open_positions_cost": round(open_cost, 2),
        "realized_pl": round(realized, 2),
        "realized_pl_pct": round(realized / account["starting_cash"] * 100, 2),
        "est_tax": tax_total,
        "after_tax_pl": round(realized - tax_total, 2),
        "tax_by_year": tax_years,
        "closed_count": len(closed),
        "open_count": len(trades) - len(closed),
        "win_rate": round(wins / len(closed) * 100, 1) if closed else None,
        "avg_trade_pct": round(sum(trade_pcts) / len(trade_pcts), 2) if trade_pcts else None,
        "spy_pl_same_trades": round(spy_pl, 2),
        "beat_spy_by": round(realized - spy_pl, 2),
    }
