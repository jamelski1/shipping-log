"""
Central configuration for the shipping-log pipeline.

Override via environment variables.
"""

import os
from pathlib import Path

# ── Paths ────────────────────────────────────────────────────────────────────

PROJECT_ROOT = Path(__file__).parent
OUTPUT_FILE = PROJECT_ROOT / "hormuz_shipping_log.jsonl"

# ── API Keys (set as env vars) ───────────────────────────────────────────────

EIA_API_KEY = os.environ.get("EIA_API_KEY")
NEWSAPI_KEY = os.environ.get("NEWSAPI_KEY")
FRED_API_KEY = os.environ.get("FRED_API_KEY")

# ── Pipeline defaults ───────────────────────────────────────────────────────

DEFAULT_LOCATION = "Strait of Hormuz"
MAX_NEWS_PER_QUERY = 75
GDELT_RATE_LIMIT_SECONDS = 5
MONITOR_INTERVAL_MINUTES = 60
MONITOR_LOOKBACK_HOURS = 6
