# Stock-AI

**An event-driven research system that tests one question: when a big, healthy company's stock drops sharply because of PR noise (executive drama, rumors, viral controversy) rather than real business damage, does it bounce back?**

Every weekday morning it scans the S&P 100, pulls the news behind any sharp drop, asks an LLM to classify the cause, and runs a controlled paper-trading experiment to see whether the signal actually beats the market.

> **Research and paper trading only. Not financial advice. No real money is traded, and nothing here is a recommendation to buy or sell anything.**

![Alerts tab](docs/alerts.png)

<sub>Screenshots use sample data.</sub>

## How it works

```
5:00 AM PT, Mon-Fri (cron on AWS EC2)
  1. Scan     Finnhub /quote for all 100 tickers -> flag drops of 4% or more
  2. News     Finnhub /company-news -> relevance filter -> top 10 articles
  3. Health   P/E, revenue growth, debt/equity, market cap
  4. Classify Gemini returns structured JSON: PR_NOISE / FUNDAMENTAL / UNCLEAR
  5. Bots     three paper-trading bots fill, exit, and place orders
  6. Notify   held until exactly 5:30 AM, then pushed via ntfy
Dashboard: FastAPI + plain HTML/JS, private behind Cloudflare Zero Trust
```

## The experiment

Three bots start with the same $10,000 and use the same exit rules (+10% take profit, -7% stop loss, 30-day time limit). **Only their buy rule differs:**

| Bot | Buys | Tests |
|---|---|---|
| Strict | `PR_NOISE` with confidence >= 0.8 | the actual hypothesis |
| Loose | `PR_NOISE` with confidence >= 0.6 | the same idea with more trades |
| Control | every 4%+ drop, ignoring the LLM | "is this just buying dips?" |

If Strict beats Control, the LLM's judgment adds value. If neither beats SPY over the same period, the market is doing its job. Both outcomes are results.

Results are reported as **account return %** (growth of the whole $10k) and **per-trade return %** (pick quality, ignoring idle cash), and are split by tier: the 25 largest companies vs. the rest of the S&P 100.

![Experiment tab](docs/experiment.png)

## Engineering decisions worth noting

- **No lookahead bias.** A bot decides at 5 AM, before the market opens, so it can't buy at yesterday's close. Orders fill at the *next* trading day's close, recorded by the following morning's run. Holidays leave orders pending.
- **News relevance filter.** Finnhub tags market-wide roundups ("Stock Market Today...") to every ticker they mention. Taking the 10 newest articles gave the classifier mostly noise. Articles are now scored by whether the company is named in the headline or summary, roundup patterns are penalized, and zero-score articles are dropped. Tickers that are also everyday words or products (RTX graphics cards, USB-C) are excluded from ticker matching.
- **Never trust LLM output just because it parsed.** Gemini is forced into a JSON schema, and its answer is still validated: invalid classes are rejected, confidence is clamped, and any article URL it cites that it wasn't actually given is dropped.
- **Model fallback.** Free-tier models return 503 under load. The classifier tries the main model, then backups, with no waiting in between. It only backs off (10s, then 30s) if every model is busy.
- **Version-proof error handling.** On Python 3.9, `socket.timeout` isn't a `TimeoutError`, which crashed an early version. All network failures are now caught as `OSError`.
- **Daylight-saving-proof cron.** The server clock is UTC, so cron fires at both 12:00 and 13:00 UTC, and a Pacific-hour guard makes the wrong one exit immediately.
- **A blind second opinion.** Each alert can generate a prompt for another LLM (Claude) that deliberately leaves out Gemini's verdict, so the second opinion isn't anchored by the first.
- **Fits on a 1 GB server.** No local models, no pandas. Prices come from plain `urllib`, storage is SQLite, and the dashboard reads saved daily snapshots, so loading a page never calls an API or an LLM.
- **Idempotent daily runs.** Re-running the same day reuses alerts, skips already-classified tickers (saving LLM quota), and never sends a notification twice. One ticker failing never stops the others.

![My Trades tab](docs/trades.png)

## Stack

Python 3 · Finnhub (free tier) · Gemini API (free tier) · SQLite · FastAPI · vanilla JS · ntfy · AWS EC2 + Nginx + PM2 · Cloudflare Zero Trust · $0/month in API costs

## Layout

```
config.py              watchlist (S&P 100 + company names), thresholds, tiers
db.py, db/schema.sql   SQLite schema, migrations, helpers
pipeline/
  fetch_prices.py      scan for drops
  fetch_news.py        news + relevance scoring
  fetch_metrics.py     company health snapshot
  classify.py          Gemini classification, validation, model fallback
  bots.py              paper-trading experiment
  notify.py            ntfy alerts + daily summary
  run_daily.py         the 5 AM job
dashboard/             FastAPI app + static frontend
deploy/                Nginx config + server setup script
```

## Limitations

- Prices are daily closes, so intraday moves and slippage aren't modeled.
- Tax figures are simplified estimates using user-entered rates.
- Large banks also publish analyst ratings, so some of "their" news is about other companies.
- Meaningful results need dozens of trades, which means months of data.

## License

Copyright (c) 2026. All rights reserved. The code is public so it can be read and reviewed. It may not be copied, modified, or redistributed without permission. See [LICENSE](LICENSE).
