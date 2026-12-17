"""Step 3: ask Gemini whether a drop is PR noise or fundamental damage.

One request per flagged ticker (free tier has a low requests/minute limit).
Gemini is forced to answer in a fixed JSON shape, and we still validate it:
never trust an LLM's output just because it parsed.

Run:  python3 -m pipeline.classify CRM DIS   (live test, prints only, no DB writes)
"""
import json
import sys
import time
import urllib.error
import urllib.request

import config

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_URL = GEMINI_BASE + "/models/{model}:generateContent"
CLASSES = ["PR_NOISE", "FUNDAMENTAL", "UNCLEAR"]

GEMINI_TIMEOUT_SEC = 90
RETRY_WAITS_SEC = [10, 30]          # wait before 2nd and 3rd attempt
RETRYABLE_HTTP = {429, 500, 502, 503, 504}   # busy / rate-limited / server hiccup

RULES = """You are a skeptical equity analyst. A large, well-known stock just dropped.
Decide whether the drop is an emotional/PR overreaction or reflects real damage
to the business, using ONLY the articles and numbers provided.

Classify as:
- PR_NOISE: executive drama, rumors (especially debunked ones), viral controversy,
  lawsuits unlikely to matter financially, analyst downgrades based ONLY on
  valuation ("stock got too expensive"), or being dragged down by unrelated news.
- FUNDAMENTAL: earnings/revenue misses, weak or cut guidance, lost major customers,
  regulatory action that hits revenue, serious product failures, or analyst
  downgrades citing real business problems (slowing growth, competitive threats).
- UNCLEAR: no company-specific news explains the drop, the articles conflict,
  or there isn't enough information. Prefer UNCLEAR over guessing.

confidence: 0.0-1.0, how sure you are. Above 0.8 only if the articles clearly
support it. catalyst: one short line naming what caused the drop (or
"No clear catalyst"). reasoning: 2-3 sentences. key_urls: the 1-3 article URLs
you relied on most, copied exactly from the list below."""

RESPONSE_SCHEMA = {
    "type": "OBJECT",
    "properties": {
        "classification": {"type": "STRING", "enum": CLASSES},
        "confidence": {"type": "NUMBER"},
        "catalyst": {"type": "STRING"},
        "reasoning": {"type": "STRING"},
        "key_urls": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": ["classification", "confidence", "catalyst", "reasoning", "key_urls"],
}


def _fmt(v, suffix=""):
    return "n/a" if v is None else f"{v}{suffix}"


def build_prompt(alert, metrics, articles):
    lines = [
        RULES, "",
        f"TICKER: {alert['ticker']}",
        f"MOVE: {alert['prev_close']:.2f} -> {alert['price']:.2f} ({alert['drop_pct']:+.2f}%) on {alert['run_date']}",
        f"HEALTH: P/E {_fmt(metrics.get('pe'))}, revenue growth YoY {_fmt(metrics.get('revenue_growth'), '%')}, "
        f"debt/equity {_fmt(metrics.get('debt_to_equity'))}, market cap ${_fmt(metrics.get('market_cap'), 'M')}",
        "", f"ARTICLES ({len(articles)}):",
    ]
    if not articles:
        lines.append("(none found: no company-specific news)")
    for a in articles:
        lines.append(f"- [{a['published_at']}] {a['source']}: {a['headline']}")
        if a.get("summary"):
            lines.append(f"  summary: {a['summary'][:400]}")
        lines.append(f"  url: {a['url']}")
    return "\n".join(lines)


def call_gemini(prompt, model=None):
    """Send one prompt; return Gemini's raw text. Key goes in a header, not the URL."""
    body = json.dumps({
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.2,               # low = consistent, less creative
            "responseMimeType": "application/json",
            "responseSchema": RESPONSE_SCHEMA,
        },
    }).encode()
    req = urllib.request.Request(
        GEMINI_URL.format(model=model or config.GEMINI_MODEL), data=body, method="POST",
        headers={"Content-Type": "application/json", "x-goog-api-key": config.GEMINI_KEY},
    )
    with urllib.request.urlopen(req, timeout=GEMINI_TIMEOUT_SEC) as resp:
        data = json.loads(resp.read())
    return data["candidates"][0]["content"]["parts"][0]["text"]


def parse_result(text, allowed_urls):
    """Validate Gemini's JSON. Returns a clean dict, or None if unusable."""
    text = text.strip()
    if text.startswith("```"):                      # strip ```json fences if present
        text = text.strip("`").removeprefix("json").strip()
    try:
        r = json.loads(text)
    except json.JSONDecodeError:
        return None
    if r.get("classification") not in CLASSES:
        return None
    try:
        conf = min(max(float(r.get("confidence", 0)), 0.0), 1.0)
    except (TypeError, ValueError):
        return None
    # Anti-hallucination: only keep URLs we actually gave it.
    urls = [u for u in (r.get("key_urls") or []) if u in allowed_urls][:3]
    return {
        "classification": r["classification"],
        "confidence": round(conf, 2),
        "catalyst": (r.get("catalyst") or "").strip()[:200] or "No clear catalyst",
        "reasoning": (r.get("reasoning") or "").strip()[:1000],
        "key_urls": urls,
    }


def _short_http_error(e):
    """Pull just the human message out of Google's error JSON."""
    body = e.read().decode(errors="replace")
    try:
        return f"HTTP {e.code}: {json.loads(body)['error']['message']}"
    except (ValueError, KeyError, TypeError):
        return f"HTTP {e.code}: {body[:200]}"


def classify(alert, metrics, articles, models=None, sleep=time.sleep):
    """Full step with model fallback + retries. Returns (result, error); never raises.

    Each round tries every model in order (main first, then backups) with no
    waiting in between. Only if ALL are busy do we wait and start a new round.

    Network errors are caught as OSError on purpose: on Python 3.9 (your Mac)
    socket.timeout is NOT a TimeoutError, but every network error is an OSError.
    """
    models = models or config.GEMINI_MODELS
    prompt = build_prompt(alert, metrics, articles)
    err = None
    for rnd in range(len(RETRY_WAITS_SEC) + 1):
        if rnd:
            wait = RETRY_WAITS_SEC[rnd - 1]
            print(f"  all models busy -> waiting {wait}s (round {rnd + 1})", flush=True)
            sleep(wait)
        for model in models:
            try:
                text = call_gemini(prompt, model)
            except urllib.error.HTTPError as e:   # must come before OSError (subclass)
                err = f"{model} {_short_http_error(e)}"
                print(f"  {err}", flush=True)
                if e.code in RETRYABLE_HTTP:
                    continue                       # try the next model
                if len(models) > 1 and e.code in (400, 404):
                    continue                       # bad name for this one; others may work
                return None, err
            except OSError as e:                   # timeouts, DNS, connection resets
                err = f"{model} network error: {type(e).__name__}: {e}"
                print(f"  {err}", flush=True)
                continue
            except (KeyError, IndexError, ValueError) as e:
                return None, f"{model} response had unexpected shape: {type(e).__name__}: {e}"
            result = parse_result(text, {a["url"] for a in articles})
            if not result:
                return None, f"{model} unusable output: {text[:300]}"
            result["model"] = model
            return result, None
    return None, f"gave up after {len(RETRY_WAITS_SEC) + 1} rounds; last error: {err}"


def list_models():
    """Print models this API key can call generateContent on."""
    req = urllib.request.Request(f"{GEMINI_BASE}/models?pageSize=1000",
                                 headers={"x-goog-api-key": config.GEMINI_KEY})
    with urllib.request.urlopen(req, timeout=30) as resp:
        data = json.loads(resp.read())
    names = sorted(m["name"].removeprefix("models/") for m in data.get("models", [])
                   if "generateContent" in m.get("supportedGenerationMethods", []))
    for n in names:
        print(("  * " if n in config.GEMINI_MODELS else "    ") + n)
    print("\n(* = currently in your GEMINI_MODEL / GEMINI_FALLBACK_MODELS)")


def should_notify(result):
    return (result is not None
            and result["classification"] == config.NOTIFY_CLASS
            and result["confidence"] >= config.NOTIFY_MIN_CONFIDENCE)


if __name__ == "__main__":
    if sys.argv[1:] == ["--models"]:
        list_models()
        sys.exit()
    from pipeline.fetch_metrics import get_metrics
    from pipeline.fetch_news import get_news
    from pipeline.fetch_prices import get_quote

    for t in sys.argv[1:] or ["CRM"]:
        q = get_quote(t)
        m = get_metrics(t)
        arts = get_news(t, q["run_date"])
        print(f"\n=== {t} {q['drop_pct']:+.2f}% | {len(arts)} articles | {m} ===")
        print(f"  asking Gemini {config.GEMINI_MODELS} ...", flush=True)
        started = time.time()
        result, err = classify(q, m, arts)
        print(f"  Gemini answered in {time.time() - started:.1f}s")
        if err:
            print("ERROR:", err)
            continue
        print(json.dumps(result, indent=2))
        print("Would push [IMPORTANT] alert:", should_notify(result))
