"""Company health snapshot from Finnhub /stock/metric (free tier).

Gives Gemini context: a strong company dropping on noise looks different
from a weak, over-indebted one dropping on bad news.
"""
import json
import urllib.parse
import urllib.request

import config

FINNHUB_METRIC_URL = "https://finnhub.io/api/v1/stock/metric"


def get_metrics(ticker):
    params = urllib.parse.urlencode({"symbol": ticker, "metric": "all", "token": config.FINNHUB_KEY})
    with urllib.request.urlopen(f"{FINNHUB_METRIC_URL}?{params}", timeout=20) as resp:
        return parse_metrics(json.loads(resp.read()))


def _first(m, *keys):
    """Finnhub field names vary by company; take the first one present."""
    for k in keys:
        v = m.get(k)
        if isinstance(v, (int, float)):
            return round(float(v), 2)
    return None


def parse_metrics(data):
    m = (data or {}).get("metric") or {}
    return {
        "pe": _first(m, "peTTM", "peBasicExclExtraTTM", "peExclExtraTTM"),
        "revenue_growth": _first(m, "revenueGrowthTTMYoy", "revenueGrowthQuarterlyYoy"),  # percent
        "debt_to_equity": _first(m, "totalDebt/totalEquityQuarterly", "totalDebt/totalEquityAnnual"),
        "market_cap": _first(m, "marketCapitalization"),  # millions USD
    }
