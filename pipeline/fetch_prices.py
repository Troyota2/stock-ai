"""Step 1 of the daily pipeline: find watchlist tickers that dropped hard.

At 5:30 AM PT the market hasn't opened, so Finnhub's /quote returns:
    c  = last regular-session close (yesterday)
    pc = the close before that
    dp = percent change between them
That's exactly "yesterday's regular-session drop".

Uses only the standard library (no requests needed).
Run:  python3 -m pipeline.fetch_prices            (real data, -4% threshold)
      python3 -m pipeline.fetch_prices -1.0       (lower threshold to test)
"""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo

import config

FINNHUB_QUOTE_URL = "https://finnhub.io/api/v1/quote"
MARKET_TZ = ZoneInfo("America/New_York")
REQUEST_GAP_SEC = 1.1  # free tier = 60 calls/min; stay under it


def get_quote(ticker):
    """Return a dict for one ticker, or raise ValueError if Finnhub has no data."""
    params = urllib.parse.urlencode({"symbol": ticker, "token": config.FINNHUB_KEY})
    with urllib.request.urlopen(f"{FINNHUB_QUOTE_URL}?{params}", timeout=15) as resp:
        data = json.loads(resp.read())
    return parse_quote(ticker, data)


def parse_quote(ticker, data):
    """Turn Finnhub's raw JSON into our own shape. Split out so it's testable."""
    # Finnhub returns all zeros for unknown symbols instead of an error.
    if not data or not data.get("c") or not data.get("pc"):
        raise ValueError(f"{ticker}: no quote data (bad symbol?) -> {data}")
    price, prev_close = float(data["c"]), float(data["pc"])
    drop_pct = round((price - prev_close) / prev_close * 100, 2)
    run_date = datetime.fromtimestamp(data["t"], MARKET_TZ).strftime("%Y-%m-%d")
    return {
        "ticker": ticker,
        "run_date": run_date,      # the trading day the close belongs to
        "price": price,
        "prev_close": prev_close,
        "drop_pct": drop_pct,
    }


def find_drops(tickers, threshold=config.DROP_THRESHOLD_PCT, fetch=get_quote):
    """Return (drops, all_quotes, errors). `fetch` is swappable for tests."""
    drops, quotes, errors = [], [], []
    for i, ticker in enumerate(tickers):
        if i:
            time.sleep(REQUEST_GAP_SEC if fetch is get_quote else 0)
        try:
            q = fetch(ticker)
        except (ValueError, urllib.error.URLError, TimeoutError) as e:
            errors.append((ticker, str(e)))
            continue
        quotes.append(q)
        if q["drop_pct"] <= threshold:
            drops.append(q)
    drops.sort(key=lambda q: q["drop_pct"])  # worst first
    return drops, quotes, errors


if __name__ == "__main__":
    if not config.FINNHUB_KEY:
        sys.exit("FINNHUB_KEY missing from .env")
    threshold = float(sys.argv[1]) if len(sys.argv) > 1 else config.DROP_THRESHOLD_PCT
    print(f"Checking {len(config.WATCHLIST)} tickers, threshold {threshold}% ...\n")
    drops, quotes, errors = find_drops(config.WATCHLIST, threshold)

    for q in sorted(quotes, key=lambda q: q["drop_pct"]):
        flag = "  <-- DROP" if q in drops else ""
        print(f"{q['ticker']:6} {q['run_date']}  {q['prev_close']:>9.2f} -> {q['price']:>9.2f}  {q['drop_pct']:+6.2f}%{flag}")
    print(f"\n{len(drops)} flagged, {len(quotes)} ok, {len(errors)} errors")
    for t, e in errors:
        print(f"  ERROR {t}: {e}")
