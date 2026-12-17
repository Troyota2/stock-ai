"""Step 4: push notifications through ntfy.sh.

Two kinds of message:
  - alert:   a likely overreaction (PR_NOISE, confidence >= 0.8). High priority.
  - summary: sent EVERY run, low priority (no sound). Doubles as a heartbeat:
             if it ever stops showing up, the pipeline is broken.

Run:  python3 -m pipeline.notify --test     (sends one test message to your phone)
"""
import sys
import urllib.parse
import urllib.request

import config

NTFY_BASE = "https://ntfy.sh"


def _header_safe(text):
    """HTTP headers must be latin-1. Swap anything else (emoji, fancy dashes)."""
    return text.replace("\u2212", "-").replace("\u2014", "-").encode("latin-1", "replace").decode("latin-1")


def send(title, message, priority="default", tags=(), click=config.DASHBOARD_URL):
    """POST one notification. Returns True on success. Never raises."""
    if not config.NTFY_TOPIC:
        print("  ntfy: NTFY_TOPIC missing, skipping push")
        return False
    headers = {"Title": _header_safe(title), "Priority": priority}
    if tags:
        headers["Tags"] = ",".join(tags)      # ntfy turns tag names into emoji
    if click:
        headers["Click"] = click              # tap notification -> open dashboard
    req = urllib.request.Request(
        f"{NTFY_BASE}/{urllib.parse.quote(config.NTFY_TOPIC)}",
        data=message.encode("utf-8"), headers=headers, method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return 200 <= resp.status < 300
    except OSError as e:                      # includes HTTPError, timeouts
        print(f"  ntfy error: {type(e).__name__}: {e}")
        return False


def format_alert(alert, result):
    title = f"IMPORTANT: {alert['ticker']} {alert['drop_pct']:+.1f}% looks like an overreaction"
    body = (f"{result['catalyst']}\n"
            f"PR_NOISE, {result['confidence']:.0%} confidence\n\n"
            f"{result['reasoning']}")
    return title, body


def format_summary(run_date, n_checked, drops, n_alerts, errors, events=()):
    """drops: list of (quote, result_or_None)."""
    title = f"Stock-AI {run_date}: " + (f"{n_alerts} alert(s)" if n_alerts else
                                         f"{len(drops)} drop(s), no alerts" if drops else "nothing noteworthy")
    lines = [f"{n_checked} tickers checked, {len(drops)} dropped past threshold."]
    for q, r in drops:
        verdict = f"{r['classification']} {r['confidence']:.0%}" if r else "not classified"
        lines.append(f"- {q['ticker']} {q['drop_pct']:+.2f}%: {verdict}")
    if events:
        lines.append("\nPaper trading:")
        lines += [f"- {e}" for e in events]
    if errors:
        lines.append(f"\n{len(errors)} error(s): " + ", ".join(t for t, _ in errors))
    return title, "\n".join(lines)


def send_alert(alert, result):
    title, body = format_alert(alert, result)
    return send(title, body, priority="high", tags=["rotating_light"])


def send_summary(run_date, n_checked, drops, n_alerts, errors, events=()):
    title, body = format_summary(run_date, n_checked, drops, n_alerts, errors, events)
    return send(title, body, priority="low", tags=["bar_chart"])


if __name__ == "__main__":
    if sys.argv[1:] == ["--test"]:
        ok = send("Stock-AI test", "If you can read this, notify.py works.", priority="default", tags=["white_check_mark"])
        print("sent!" if ok else "failed (see error above)")
    else:
        print("usage: python3 -m pipeline.notify --test")
