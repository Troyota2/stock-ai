"""Closing prices for auto-filling paper trades.

Today -> Finnhub /quote (reliable, already used by the pipeline).
Past dates -> Yahoo's chart endpoint via plain urllib (no yfinance/pandas,
which would eat RAM on the t3.micro). Weekends/holidays use the last
trading day's close on or before the date.
"""
import json
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone

from pipeline.fetch_prices import MARKET_TZ, get_quote

YAHOO_URL = "https://query1.finance.yahoo.com/v8/finance/chart/{sym}"


def yahoo_symbol(ticker):
    return ticker.replace(".", "-")          # BRK.B (Finnhub) -> BRK-B (Yahoo)


def parse_yahoo_close(data, on_date):
    """Last close on or before on_date from Yahoo chart JSON, or None."""
    try:
        res = data["chart"]["result"][0]
        stamps = res["timestamp"]
        closes = res["indicators"]["quote"][0]["close"]
    except (KeyError, IndexError, TypeError):
        return None
    best = None
    for ts, close in zip(stamps, closes):
        if close is None:
            continue
        d = datetime.fromtimestamp(ts, MARKET_TZ).date()
        if d <= on_date:
            best = (d, round(float(close), 2))
    return best                                # (actual_trading_date, close)


def yahoo_close(ticker, on_date):
    start = datetime.combine(on_date - timedelta(days=10), datetime.min.time(), timezone.utc)
    end = datetime.combine(on_date + timedelta(days=1), datetime.min.time(), timezone.utc)
    q = urllib.parse.urlencode({"period1": int(start.timestamp()), "period2": int(end.timestamp()),
                                "interval": "1d"})
    req = urllib.request.Request(YAHOO_URL.format(sym=urllib.parse.quote(yahoo_symbol(ticker))) + "?" + q,
                                 headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        return parse_yahoo_close(json.loads(resp.read()), on_date)


def close_on(ticker, on_date):
    """Return (trading_date_str, price). Raises ValueError if unavailable."""
    if isinstance(on_date, str):
        on_date = date.fromisoformat(on_date)
    today = datetime.now(MARKET_TZ).date()
    if on_date > today:
        raise ValueError("date is in the future")
    if on_date == today:
        q = get_quote(ticker)                  # latest price (live during market hours)
        return today.isoformat(), q["price"]
    found = yahoo_close(ticker, on_date)
    if not found:
        raise ValueError(f"no price found for {ticker} on/before {on_date}")
    return found[0].isoformat(), found[1]
