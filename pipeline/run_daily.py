"""The 5:30 AM job: scan -> news -> metrics -> Gemini -> save -> notify.

Safe to re-run the same day: existing alerts are reused, already-classified
alerts skip Gemini (saves quota), and already-notified alerts don't re-push.
One ticker failing never stops the others.

Run:  python3 -m pipeline.run_daily
Test: python3 -m pipeline.run_daily --threshold -1 --db test_run.db

Cron runs this at 5:00 AM PT with --send-at 05:30: all the work happens first,
then notifications are held and sent together at exactly 5:30.

Cron note: the server clock is UTC, and 5:30 AM Pacific is 13:30 UTC in winter
but 12:30 UTC in summer (daylight saving). So cron fires at BOTH times and
--only-pt-hour 5 makes the wrong one exit immediately. Works year-round with
no timezone support needed from cron itself.
"""
import argparse
import json
import time
from datetime import datetime
from zoneinfo import ZoneInfo

import config
import db
from pipeline import classify as cls
from pipeline import bots, fetch_metrics, fetch_news, fetch_prices, notify


def process_drop(conn, q, log=print, allow_classify=True):
    """Handle one flagged ticker. Returns (alert_id, result_or_None, wants_push).
    Doesn't send anything itself, so run() can hold pushes until --send-at."""
    alert_id = db.save_alert(conn, q)
    row = db.get_alert(conn, alert_id)

    if not row["classification"] and not allow_classify:
        log(f"  {q['ticker']}: saved, but skipped Gemini (daily cap of {config.MAX_CLASSIFY_PER_RUN} reached)")
        return alert_id, None, False

    if row["classification"]:                      # re-run: already done today
        log(f"  {q['ticker']}: already classified ({row['classification']}), skipping Gemini")
        result = {"classification": row["classification"], "confidence": row["confidence"],
                  "catalyst": row["catalyst"], "reasoning": row["reasoning"],
                  "key_urls": json.loads(row["key_urls"] or "[]")}
    else:
        try:
            metrics = fetch_metrics.get_metrics(q["ticker"])
        except OSError as e:
            log(f"  {q['ticker']}: metrics failed ({e}), continuing without")
            metrics = {}
        db.save_metrics(conn, alert_id, metrics)

        try:
            articles = fetch_news.get_news(q["ticker"], q["run_date"])
        except OSError as e:
            log(f"  {q['ticker']}: news failed ({e}), continuing without")
            articles = []
        db.save_articles(conn, alert_id, articles)
        conn.commit()                              # save progress before the slow AI call

        log(f"  {q['ticker']}: {len(articles)} articles, asking Gemini...")
        result, err = cls.classify(q, metrics, articles)
        if err:
            log(f"  {q['ticker']}: classify failed: {err}")
            return alert_id, None, False
        db.save_classification(conn, alert_id, result)
        conn.commit()
        log(f"  {q['ticker']}: {result['classification']} {result['confidence']:.0%} "
            f"({result.get('model')}) - {result['catalyst']}")

    return alert_id, result, cls.should_notify(result) and not row["notified"]


PT = ZoneInfo("America/Los_Angeles")


def is_pt_hour(hour, now=None):
    """True if it's currently `hour` o'clock in Pacific time."""
    now = now or datetime.now(PT)
    return now.hour == hour


def seconds_until(send_at, now=None):
    """Seconds from now until today's HH:MM Pacific (0 if already past)."""
    now = now or datetime.now(PT)
    hh, mm = map(int, send_at.split(":"))
    target = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
    return max(0.0, (target - now).total_seconds())


def run(threshold=config.DROP_THRESHOLD_PCT, db_path=config.DB_PATH, log=print,
        send_at=None, sleep=time.sleep, now=None):
    started = time.time()
    log(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] Stock-AI run, threshold {threshold}%")
    db.init_db(db_path)
    conn = db.get_conn(db_path)

    drops, quotes, errors = fetch_prices.find_drops(config.WATCHLIST, threshold)
    log(f"  {len(quotes)} quotes, {len(drops)} drop(s), {len(errors)} price error(s)")

    results, pending, alerts = [], [], []
    for i, q in enumerate(drops):                  # drops are sorted worst-first
        try:
            alert_id, result, wants_push = process_drop(
                conn, q, log, allow_classify=i < config.MAX_CLASSIFY_PER_RUN)
        except Exception as e:                     # last-resort guard: never kill the run
            log(f"  {q['ticker']}: unexpected error: {type(e).__name__}: {e}")
            errors.append((q["ticker"], str(e)))
            alert_id, result, wants_push = None, None, False
        results.append((q, result))
        if alert_id is not None:
            alerts.append((alert_id, q, result))
        if wants_push:
            pending.append((alert_id, q, result))

    # Paper-trading experiment: fills, exits, new bot orders, daily snapshot.
    bot_events = []
    try:
        try:
            spy = fetch_prices.get_quote("SPY")["price"]
        except (ValueError, OSError) as e:
            log(f"  SPY quote failed ({e}); SPY comparisons will show n/a")
            spy = None
        bot_events = bots.run_bots(conn, {q["ticker"]: q for q in quotes}, spy, alerts,
                                   get_quote=fetch_prices.get_quote, log=log)
        for ev in bot_events:
            log(f"  bot: {ev}")
    except Exception as e:                         # never let the experiment kill alerts
        log(f"  bots failed: {type(e).__name__}: {e}")
        errors.append(("bots", str(e)))

    # Hold all notifications until send_at so they arrive at a consistent time.
    if send_at:
        wait = seconds_until(send_at, now)
        if wait:
            log(f"  work done in {time.time() - started:.0f}s; holding notifications {wait:.0f}s until {send_at} PT")
            sleep(wait)
        else:
            log(f"  past {send_at} PT already, sending now")

    n_alerts = 0
    for alert_id, q, result in pending:
        if notify.send_alert(q, result):
            db.mark_notified(conn, alert_id)
            conn.commit()
            n_alerts += 1

    run_date = quotes[0]["run_date"] if quotes else datetime.now().strftime("%Y-%m-%d")
    notify.send_summary(run_date, len(quotes), results, n_alerts, errors, bot_events)
    conn.close()
    log(f"  done in {time.time() - started:.0f}s: {n_alerts} alert(s) pushed")
    return results, n_alerts, errors


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--threshold", type=float, default=config.DROP_THRESHOLD_PCT)
    ap.add_argument("--db", default=str(config.DB_PATH), help="use a separate file for tests")
    ap.add_argument("--only-pt-hour", type=int, default=None,
                    help="exit unless the current Pacific-time hour equals this (for cron)")
    ap.add_argument("--send-at", default=None, metavar="HH:MM",
                    help="hold notifications until this Pacific time (e.g. 05:30)")
    args = ap.parse_args()
    if args.only_pt_hour is not None and not is_pt_hour(args.only_pt_hour):
        raise SystemExit(0)                        # the off-season cron slot: do nothing
    run(args.threshold, args.db, send_at=args.send_at)
