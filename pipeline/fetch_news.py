"""Step 2 of the daily pipeline: pull recent news for a flagged ticker.

Window: 2 days before the drop's trading day -> today (catches the cause
of the drop plus after-hours follow-ups like "rumor debunked").
Articles are ranked by RELEVANCE, not recency: Finnhub tags market roundups
to every ticker they mention, so the newest 10 are often noise.
Keeps up to 10 relevant articles (score > 0), de-duplicated by URL.

Run:  python3 -m pipeline.fetch_news CRM DIS   (prints headlines, no DB writes)
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta

import config
from pipeline.fetch_prices import MARKET_TZ

FINNHUB_NEWS_URL = "https://finnhub.io/api/v1/company-news"
LOOKBACK_DAYS = 2
MAX_ARTICLES = 10

HEADLINE_HIT = 3     # company named in the headline = probably about it
SUMMARY_HIT = 1      # only in the summary = maybe about it
ROUNDUP_PENALTY = -3
ROUNDUP_PATTERNS = [
    "stock market today", "gainers and losers", "top gainers", "top losers",
    "premarket movers", "gap-down stocks", "gap-up stocks", "portfolio - q",
]


def _mentions(text, word, ignore_case=True):
    """Whole-word match that also works for names like 'J&J' or 'BRK.B'."""
    flags = re.IGNORECASE if ignore_case else 0
    return re.search(rf"(?<![A-Za-z0-9]){re.escape(word)}(?![A-Za-z0-9])", text, flags) is not None


def score_article(item, ticker):
    """How likely is this article to actually be about `ticker`?"""
    names = config.WATCHLIST.get(ticker, [])
    headline = item.get("headline") or ""
    summary = item.get("summary") or ""

    def hit(text):
        if any(_mentions(text, n) for n in names):
            return True
        # Tickers are case-sensitive and skipped if 1-2 letters (V, MA, HD...).
        return (len(ticker) > 2 and ticker not in config.NO_TICKER_MATCH
                and _mentions(text, ticker, ignore_case=False))

    score = HEADLINE_HIT if hit(headline) else (SUMMARY_HIT if hit(summary) else 0)
    if any(p in headline.lower() for p in ROUNDUP_PATTERNS):
        score += ROUNDUP_PENALTY
    return score


def news_window(run_date, today=None):
    """Return (from, to) date strings for the Finnhub query."""
    start = date.fromisoformat(run_date) - timedelta(days=LOOKBACK_DAYS)
    end = today or datetime.now(MARKET_TZ).date()
    return start.isoformat(), end.isoformat()


def get_news(ticker, run_date):
    """Fetch raw Finnhub news for one ticker and return cleaned articles."""
    start, end = news_window(run_date)
    params = urllib.parse.urlencode(
        {"symbol": ticker, "from": start, "to": end, "token": config.FINNHUB_KEY}
    )
    with urllib.request.urlopen(f"{FINNHUB_NEWS_URL}?{params}", timeout=20) as resp:
        raw = json.loads(resp.read())
    return clean_news(raw, ticker)


def clean_news(raw, ticker):
    """Finnhub JSON list -> our article dicts, most relevant first."""
    seen, scored = set(), []
    for item in raw or []:
        url, headline = item.get("url"), (item.get("headline") or "").strip()
        if not url or not headline or url in seen:
            continue
        seen.add(url)
        score = score_article(item, ticker)
        if score <= 0:
            continue
        scored.append((score, item.get("datetime", 0), {
            "headline": headline,
            "source": item.get("source"),
            "url": url,
            "published_at": datetime.fromtimestamp(item.get("datetime", 0), MARKET_TZ)
                                    .strftime("%Y-%m-%d %H:%M"),
            "summary": (item.get("summary") or "").strip() or None,
            "score": score,
        }))
    # Highest score first; newer wins ties.
    scored.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return [article for _, _, article in scored[:MAX_ARTICLES]]


if __name__ == "__main__":
    tickers = sys.argv[1:] or ["CRM"]
    today = datetime.now(MARKET_TZ).date().isoformat()
    for t in tickers:
        articles = get_news(t, today)
        print(f"\n=== {t}: {len(articles)} articles ({' -> '.join(news_window(today))}) ===")
        for a in articles:
            print(f"  (score {a['score']:+d}) [{a['published_at']}] {a['source']}: {a['headline']}")
