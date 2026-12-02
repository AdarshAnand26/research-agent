"""Centralized configuration constants for models, limits, timeouts, and source ranking."""

from __future__ import annotations

from pathlib import Path

# LLM defaults and retry/timeout settings
DEFAULT_MODEL = "gemini-3.1-flash-lite"
DEFAULT_FALLBACK_MODELS = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.6-flash",
    "gemini-3.7-flash",
    "gemini-3.8-flash",
)
DEFAULT_MAX_LLM_CALLS = 15
DEFAULT_MIN_LLM_INTERVAL_S = 2.0
DEFAULT_LLM_MAX_RETRIES = 3
DEFAULT_LLM_BASE_BACKOFF_S = 2.0
MAX_BACKOFF_WAIT_S = 30.0
LLM_HTTP_TIMEOUT_MS = 30000
MODEL_CHECK_TIMEOUT_MS = 15000
MODEL_CHECK_MAX_OUTPUT_TOKENS = 10
DEFAULT_DAILY_QUOTA_FALLBACK_S = 3600.0
MIN_QUOTA_COOLDOWN_S = 60.0

# Disk cache settings
DEFAULT_CACHE_DIR = Path(".cache")
DEFAULT_CACHE_TTL_S = 86400

# Tool limits and HTTP settings
DEFAULT_SEARCH_MAX_RESULTS = 5
MAX_SEARCH_RESULTS = 15
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/124.0.0.0 Safari/537.36"
)
FETCH_TIMEOUT_S = 10
DEFAULT_FETCH_MAX_CHARS = 4000
MIN_FETCH_MAX_CHARS = 200
MAX_FETCH_MAX_CHARS = 20000
MIN_USEFUL_TEXT_CHARS = 100
MAX_ABS_EXPONENT = 1000
MAX_EXPR_LENGTH = 500

# Planner, executor, reporter, and evaluation defaults
MIN_PLAN_STEPS = 4
MAX_PLAN_STEPS = 8
DEFAULT_MAX_TOOL_CALLS = 25
DEFAULT_MAX_RETRIES_PER_STEP = 3
DEFAULT_WALL_CLOCK_TIMEOUT_S = 300.0
DEFAULT_RETRY_BACKOFF_BASE_S = 1.0
MAX_EXTRACT_SOURCES = 3
EXTRACT_SOURCE_TEXT_CHARS = 8000
STALE_DATA_DAYS = 365
DEFAULT_EVAL_COMPANIES = ["Zomato", "Stripe", "Notion"]
DEFAULT_EVAL_OUT_DIR = "runs/eval"

# Programmatic search-result domain ranking tiers
DEFAULT_SOURCE_DOMAIN_CONFIG: dict[str, tuple[str, ...]] = {
    "exchange_ir_domains": (
        "nseindia.com",
        "bseindia.com",
        "sec.gov",
        "screener.in",
        "trendlyne.com",
    ),
    "investor_cdn_domains": (
        "cloudfront.net",
        "amazonaws.com",
        "storage.googleapis.com",
        "azureedge.net",
    ),
    "news_financial_domains": (
        "reuters.com",
        "bloomberg.com",
        "ft.com",
        "wsj.com",
        "cnbc.com",
        "economictimes.indiatimes.com",
        "indiatimes.com",
        "livemint.com",
        "moneycontrol.com",
        "business-standard.com",
        "financialexpress.com",
        "thehindubusinessline.com",
        "techcrunch.com",
        "forbes.com",
        "fortune.com",
        "spglobal.com",
        "inc42.com",
        "entrackr.com",
        "yourstory.com",
        "barrons.com",
        "finance.yahoo.com",
    ),
    "low_priority_domains": (
        "marketing91.com",
        "semrush.com",
        "similarweb.com",
        "apistemic.com",
        "cbinsights.com",
        "tracxn.com",
        "pitchbook.com",
        "owler.com",
        "crunchbase.com",
        "scribd.com",
        "slideshare.net",
        "medium.com",
        "quora.com",
        "reddit.com",
        "wikipedia.org",
        "balancedscorecardexamples.com",
        "g2.com",
        "capterra.com",
    ),
    "company_domains": (),
}

GOAL_STOPWORDS = frozenset(
    {
        "produce",
        "competitive",
        "landscape",
        "brief",
        "company",
        "market",
        "about",
        "report",
        "analysis",
        "overview",
        "competitors",
        "financial",
        "share",
        "india",
    }
)
