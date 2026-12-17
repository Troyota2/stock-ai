"""Central settings. Secrets come from .env, never from this file."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "stock_ai.db"
SCHEMA_PATH = ROOT / "db" / "schema.sql"


def _load_env(path=ROOT / ".env"):
    """Tiny .env reader so we don't need python-dotenv."""
    if not path.exists():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_env()

FINNHUB_KEY = os.environ.get("FINNHUB_KEY", "")
GEMINI_KEY = os.environ.get("GEMINI_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "")
# Optional comma-separated backups in .env, e.g. GEMINI_FALLBACK_MODELS=model-a,model-b
# Each model has its own capacity, so when one is overloaded another often isn't.
GEMINI_MODELS = [GEMINI_MODEL] + [
    m.strip() for m in os.environ.get("GEMINI_FALLBACK_MODELS", "").split(",") if m.strip()
]
NTFY_TOPIC = os.environ.get("NTFY_TOPIC", "")

# --- Detection rules (v1: drop-only) ---
DROP_THRESHOLD_PCT = -4.0   # flag if day change <= this

# --- Notification rule: only push for likely overreactions. ---
NOTIFY_CLASS = "PR_NOISE"
NOTIFY_MIN_CONFIDENCE = 0.8
DASHBOARD_URL = "https://stocks.tannerplayz.com"

# --- Watchlist: ticker -> names news headlines use for that company. ---
# Names are matched case-insensitively as whole words. Tickers of 1-2
# letters (V, MA, HD, PG) are NOT matched on their own (too many false
# hits), so give those good names.
WATCHLIST = {
    "AAPL": ["Apple"],
    "MSFT": ["Microsoft"],
    "NVDA": ["Nvidia"],
    "GOOGL": ["Google", "Alphabet"],
    "AMZN": ["Amazon"],
    "META": ["Meta", "Facebook", "Instagram"],
    "TSLA": ["Tesla"],
    "AVGO": ["Broadcom"],
    "JPM": ["JPMorgan", "JP Morgan"],
    "V": ["Visa"],
    "MA": ["Mastercard"],
    "BRK.B": ["Berkshire"],
    "UNH": ["UnitedHealth"],
    "LLY": ["Eli Lilly", "Lilly"],
    "JNJ": ["Johnson & Johnson", "J&J"],
    "PG": ["Procter & Gamble", "P&G"],
    "COST": ["Costco"],
    "WMT": ["Walmart"],
    "HD": ["Home Depot"],
    "XOM": ["Exxon", "ExxonMobil"],
    "NFLX": ["Netflix"],
    "ADBE": ["Adobe"],
    "CRM": ["Salesforce", "Slack"],
    "AMD": ["AMD"],
    "DIS": ["Disney"],
}
