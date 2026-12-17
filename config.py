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

# --- Watchlist: the S&P 100 (Wikipedia list as of Sep 21 2026; GOOG dropped as
# a duplicate share class of GOOGL). FIXED on purpose: changing the list mid-
# experiment would muddy bot results. Review by hand a few times a year.
#
# ticker -> names headlines use for that company. Names match case-insensitively
# as whole words. Tickers of 1-2 letters are never matched on their own.
WATCHLIST = {
    # --- core tier: the original 25 mega-caps ---
    "AAPL": ["Apple"], "MSFT": ["Microsoft"], "NVDA": ["Nvidia"],
    "GOOGL": ["Google", "Alphabet"], "AMZN": ["Amazon"],
    "META": ["Meta", "Facebook", "Instagram"], "TSLA": ["Tesla"],
    "AVGO": ["Broadcom"], "JPM": ["JPMorgan", "JP Morgan"], "V": ["Visa"],
    "MA": ["Mastercard"], "BRK.B": ["Berkshire"], "UNH": ["UnitedHealth"],
    "LLY": ["Eli Lilly", "Lilly"], "JNJ": ["Johnson & Johnson", "J&J"],
    "PG": ["Procter & Gamble", "P&G"], "COST": ["Costco"], "WMT": ["Walmart"],
    "HD": ["Home Depot"], "XOM": ["Exxon", "ExxonMobil"], "NFLX": ["Netflix"],
    "ADBE": ["Adobe"], "CRM": ["Salesforce", "Slack"], "AMD": ["AMD"],
    "DIS": ["Disney"],
    # --- extended tier: rest of the S&P 100 ---
    "ABBV": ["AbbVie"], "ABT": ["Abbott"], "ACN": ["Accenture"],
    "AMAT": ["Applied Materials"], "AMGN": ["Amgen"], "AMT": ["American Tower"],
    "ANET": ["Arista"], "AXP": ["American Express", "Amex"], "BA": ["Boeing"],
    "BAC": ["Bank of America"], "BKNG": ["Booking Holdings", "Booking.com"],
    "BLK": ["BlackRock"], "BMY": ["Bristol Myers", "Bristol-Myers"],
    "BNY": ["BNY Mellon"], "C": ["Citigroup", "Citi"], "CAT": ["Caterpillar"],
    "CMCSA": ["Comcast"], "COF": ["Capital One"], "COP": ["ConocoPhillips"],
    "CSCO": ["Cisco"], "CVS": ["CVS Health"], "CVX": ["Chevron"],
    "DE": ["Deere", "John Deere"], "DELL": ["Dell"], "DHR": ["Danaher"],
    "DUK": ["Duke Energy"], "EMR": ["Emerson"], "FDX": ["FedEx"],
    "GD": ["General Dynamics"], "GE": ["GE Aerospace"], "GEV": ["GE Vernova", "Vernova"],
    "GILD": ["Gilead"], "GM": ["General Motors"], "GS": ["Goldman Sachs", "Goldman"],
    "IBM": ["IBM"], "INTC": ["Intel"], "INTU": ["Intuit", "TurboTax"],
    "ISRG": ["Intuitive Surgical"], "KO": ["Coca-Cola"], "LIN": ["Linde"],
    "LMT": ["Lockheed Martin", "Lockheed"], "LOW": ["Lowe's", "Lowe\u2019s"],
    "LRCX": ["Lam Research"], "MCD": ["McDonald's", "McDonald\u2019s"],
    "MDLZ": ["Mondelez", "Mondel\u0113z"], "MDT": ["Medtronic"], "MMM": ["3M"],
    "MO": ["Altria"], "MRK": ["Merck"], "MS": ["Morgan Stanley"], "MU": ["Micron"],
    "NEE": ["NextEra"], "NOW": ["ServiceNow"], "ORCL": ["Oracle"],
    "PANW": ["Palo Alto Networks"], "PEP": ["PepsiCo", "Pepsi"], "PFE": ["Pfizer"],
    "PLTR": ["Palantir"], "PM": ["Philip Morris"], "QCOM": ["Qualcomm"],
    "RTX": ["Raytheon", "RTX Corp"], "SBUX": ["Starbucks"],
    "SCHW": ["Charles Schwab", "Schwab"], "SNDK": ["SanDisk"],
    "SO": ["Southern Company"], "T": ["AT&T"], "TMO": ["Thermo Fisher"],
    "TMUS": ["T-Mobile"], "TXN": ["Texas Instruments"], "UBER": ["Uber"],
    "UNP": ["Union Pacific"], "UPS": ["United Parcel"], "USB": ["U.S. Bancorp", "US Bancorp"],
    "VZ": ["Verizon"], "WFC": ["Wells Fargo"],
}

# Tier labels for slicing bot results (same bots trade everything).
CORE_TICKERS = set(list(WATCHLIST)[:25])

# Tickers that are also everyday words/products, so the ticker itself is NOT
# matched in headlines (RTX = Nvidia graphics cards, USB = USB-C, NOW/LOW = words).
NO_TICKER_MATCH = {"RTX", "USB", "NOW", "LOW", "COST", "CAT", "LIN", "UPS", "DELL", "AMT"}

# Gemini free-tier safety: classify at most this many drops per morning
# (biggest drops first). The rest are still saved, just unclassified.
MAX_CLASSIFY_PER_RUN = 15


def tier(ticker):
    return "core" if ticker in CORE_TICKERS else "extended"
