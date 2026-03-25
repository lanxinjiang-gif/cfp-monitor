"""
config.py — Central configuration for CFP Monitor.

All venue definitions, source URLs, scraping settings, and file paths
are defined here. Add new venues by appending to VENUES list.

Environment variables (via .env or shell) override defaults where noted.
"""

from pathlib import Path
import os

# Auto-load .env if present (silent if file missing)
try:
    from dotenv import load_dotenv
    load_dotenv(dotenv_path=Path(__file__).parent.parent / ".env", override=False)
except ImportError:
    pass

# ── Directory layout ─────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent.parent
DATA_DIR = Path(os.environ.get("CFP_DATA_DIR", str(BASE_DIR / "data")))
OUTPUT_DIR = Path(os.environ.get("CFP_OUTPUT_DIR", str(BASE_DIR / "outputs")))
LOG_DIR = BASE_DIR / "logs"
DB_PATH = Path(os.environ.get("DB_PATH", str(DATA_DIR / "accounting_cfps.db")))

# Ensure directories exist at import time
DATA_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
LOG_DIR.mkdir(parents=True, exist_ok=True)

# ── Source URLs ───────────────────────────────────────────────────────────────
SSRN_ARN_URL = "https://www.ssrn.com/index.cfm/en/arn/"
SSRN_ARN_SEARCH_URL = "https://www.ssrn.com/index.cfm/en/arn/announcements/"
SSRN_BASE_URL = "https://www.ssrn.com"

# Additional direct journal/conference CFP pages to monitor
SUPPLEMENTAL_SOURCES = [
    {
        "name": "JAR Calls",
        "url": "https://onlinelibrary.wiley.com/journal/1475679x",
        "venue_abbr": "JAR",
    },
    {
        "name": "TAR Calls",
        "url": "https://aaapubs.org/loi/accr",
        "venue_abbr": "TAR",
    },
    {
        "name": "AAA Calls for Submissions",
        "url": "https://aaahq.org/Research/Calls-for-Papers",
        "venue_abbr": None,  # covers multiple AAA venues
    },
    {
        "name": "EAA Congress",
        "url": "https://www.eaa-online.org/r/annual_congress",
        "venue_abbr": "EAA",
    },
]

# ── Venue registry ────────────────────────────────────────────────────────────
# Each entry: full_name, abbreviation, aliases (all lower-case for matching),
#             type (journal/conference), publisher, association
VENUES = [
    {
        "full_name": "Journal of Accounting Research",
        "abbreviation": "JAR",
        "aliases": [
            "journal of accounting research", "jar",
        ],
        "type": "journal",
        "publisher": "Wiley",
        "association": "AAA",
    },
    {
        "full_name": "Journal of Accounting and Economics",
        "abbreviation": "JAE",
        "aliases": [
            "journal of accounting and economics", "jae",
        ],
        "type": "journal",
        "publisher": "Elsevier",
        "association": None,
    },
    {
        "full_name": "The Accounting Review",
        "abbreviation": "TAR",
        "aliases": [
            "the accounting review", "accounting review", "tar",
        ],
        "type": "journal",
        "publisher": "AAA",
        "association": "AAA",
    },
    {
        "full_name": "Contemporary Accounting Research",
        "abbreviation": "CAR",
        "aliases": [
            "contemporary accounting research", "car",
        ],
        "type": "journal",
        "publisher": "Wiley",
        "association": "CAAA",
    },
    {
        "full_name": "Review of Accounting Studies",
        "abbreviation": "RAS",
        "aliases": [
            "review of accounting studies", "ras",
        ],
        "type": "journal",
        "publisher": "Springer",
        "association": None,
    },
    {
        "full_name": "Accounting, Organizations and Society",
        "abbreviation": "AOS",
        "aliases": [
            "accounting organizations and society",
            "accounting, organizations and society",
            "aos",
        ],
        "type": "journal",
        "publisher": "Elsevier",
        "association": None,
    },
    {
        "full_name": "Journal of Accounting and Public Policy",
        "abbreviation": "JAPP",
        "aliases": [
            "journal of accounting and public policy", "japp",
        ],
        "type": "journal",
        "publisher": "Elsevier",
        "association": None,
    },
    {
        "full_name": "Auditing: A Journal of Practice & Theory",
        "abbreviation": "AJPT",
        "aliases": [
            "auditing a journal of practice and theory",
            "auditing: a journal of practice & theory",
            "auditing a journal of practice & theory",
            "ajpt",
        ],
        "type": "journal",
        "publisher": "AAA",
        "association": "AAA Auditing Section",
    },
    {
        "full_name": "Accounting Horizons",
        "abbreviation": "AH",
        "aliases": [
            "accounting horizons", "ah",
        ],
        "type": "journal",
        "publisher": "AAA",
        "association": "AAA",
    },
    {
        "full_name": "Management Science",
        "abbreviation": "Management Science",
        "aliases": [
            "management science", "mgmt sci", "mgmt. sci.",
        ],
        "type": "journal",
        "publisher": "INFORMS",
        "association": "INFORMS",
    },
    {
        "full_name": "Journal of Information Systems",
        "abbreviation": "JIS",
        "aliases": [
            "journal of information systems", "jis",
        ],
        "type": "journal",
        "publisher": "AAA",
        "association": "AAA AIS Section",
    },
    {
        "full_name": "AAA Auditing Section Midyear Meeting",
        "abbreviation": "AAA Audit Midyear",
        "aliases": [
            "aaa auditing section midyear meeting",
            "aaa auditing midyear",
            "aaa audit midyear",
            "auditing section midyear",
            "auditing midyear",
        ],
        "type": "conference",
        "publisher": None,
        "association": "AAA Auditing Section",
    },
    {
        "full_name": "European Accounting Association Annual Congress",
        "abbreviation": "EAA",
        "aliases": [
            "european accounting association annual congress",
            "european accounting association",
            "eaa annual congress",
            "eaa congress",
            "eaa",
        ],
        "type": "conference",
        "publisher": None,
        "association": "EAA",
    },
    {
        "full_name": "AAA FARS Midyear Meeting",
        "abbreviation": "AAA FARS Midyear",
        "aliases": [
            "aaa fars midyear meeting",
            "aaa fars midyear",
            "fars midyear",
            "financial accounting and reporting section",
            "fars",
        ],
        "type": "conference",
        "publisher": None,
        "association": "AAA FARS",
    },
    {
        "full_name": "AAA AIS Midyear Meeting",
        "abbreviation": "AAA AIS Midyear",
        "aliases": [
            "aaa ais midyear meeting",
            "aaa ais midyear",
            "ais midyear",
            "accounting information systems section midyear",
        ],
        "type": "conference",
        "publisher": None,
        "association": "AAA AIS Section",
    },
]

# Pre-build a flat alias → venue lookup for O(1) matching
VENUE_ALIAS_MAP: dict[str, dict] = {}
for _v in VENUES:
    for _alias in _v["aliases"]:
        VENUE_ALIAS_MAP[_alias.lower().strip()] = _v
    # Also index by abbreviation (lower)
    VENUE_ALIAS_MAP[_v["abbreviation"].lower().strip()] = _v

# ── Announcement type keywords ────────────────────────────────────────────────
ANNOUNCEMENT_TYPE_PATTERNS = {
    # Check Special Issue first — "inviting submissions for a special issue" should
    # resolve to Special Issue, not Call for Papers.
    "Special Issue": [
        "special issue", "special section", "special forum",
        "thematic issue", "focused issue",
    ],
    # Check Conference Call before generic CFP so "Annual Meeting Call for Papers"
    # resolves to Conference Call rather than Call for Papers.
    "Conference Call": [
        "annual meeting", "midyear meeting",
        "congress", "symposium", "workshop call",
        "doctoral consortium",
    ],
    "Call for Papers": [
        "call for papers", "call for submissions", "cfp",
        "submissions invited",
    ],
}

# ── Scraping settings ─────────────────────────────────────────────────────────
USER_AGENT = (
    "CFP-Monitor/1.1 (Academic Research Tool; "
    "https://github.com/lanxinjiang-gif/cfp-monitor; "
    "contact: research@example.com)"
)
REQUEST_DELAY_SECONDS = 2.5        # polite delay between requests
MAX_RETRIES = 3
BACKOFF_FACTOR = 2.0               # exponential backoff multiplier
REQUEST_TIMEOUT = 30               # seconds
MAX_PAGES_PER_RUN = 20             # safety cap on pagination
RESPECT_ROBOTS_TXT = True

# ── Export filenames ──────────────────────────────────────────────────────────
CSV_EXPORT_FILE = OUTPUT_DIR / "latest_cfps.csv"
JSON_EXPORT_FILE = OUTPUT_DIR / "latest_cfps.json"
SUMMARY_MD_FILE = OUTPUT_DIR / "weekly_summary.md"

# ── Recommendation settings ───────────────────────────────────────────────────
# Scoring weights (must sum to 1.0)
SCORING_WEIGHTS = {
    "topic_overlap": 0.35,
    "keyword_match": 0.25,
    "domain_overlap": 0.20,
    "method_overlap": 0.10,
    "deadline_availability": 0.10,
}

STRICT_MODE_THRESHOLD = 70    # minimum score for strict mode
BROAD_MODE_THRESHOLD = 40     # minimum score for broad mode
TOP_N_RECOMMENDATIONS = 10    # default number of results

# Domain vocabulary for overlap scoring
ACCOUNTING_DOMAIN_TERMS = {
    "accounting", "auditing", "audit", "financial reporting",
    "earnings", "accruals", "disclosure", "governance",
    "internal controls", "sox", "gaap", "ifrs", "fair value",
    "revenue recognition", "managerial accounting", "tax",
    "taxation", "conservatism", "earnings management",
    "voluntary disclosure", "mandatory disclosure", "restatement",
    "big four", "big 4", "auditor", "cfo", "ceo", "board",
    "analyst", "forecast", "information asymmetry", "transparency",
}

IS_DOMAIN_TERMS = {
    "information systems", "ais", "erp", "blockchain", "ai", "artificial intelligence",
    "machine learning", "deep learning", "nlp", "natural language processing",
    "data analytics", "big data", "algorithm", "automation", "system",
    "technology", "digitization", "digital", "cybersecurity", "privacy",
    "saas", "cloud", "iot", "intelligent", "generative ai", "llm",
    "large language model", "assurance", "xbrl", "data quality",
}

# ── Logging ───────────────────────────────────────────────────────────────────
LOG_FILE = LOG_DIR / "cfp_monitor.log"
LOG_MAX_BYTES = 5 * 1024 * 1024   # 5 MB per file
LOG_BACKUP_COUNT = 3               # keep 3 rotated files

# ── Notification settings (set via .env) ─────────────────────────────────────
SLACK_WEBHOOK_URL: str = os.environ.get("SLACK_WEBHOOK_URL", "")
EMAIL_NOTIFY_TO: str = os.environ.get("EMAIL_NOTIFY_TO", "")
EMAIL_SMTP_HOST: str = os.environ.get("EMAIL_SMTP_HOST", "smtp.gmail.com")
EMAIL_SMTP_PORT: int = int(os.environ.get("EMAIL_SMTP_PORT", "587"))
EMAIL_SMTP_USER: str = os.environ.get("EMAIL_SMTP_USER", "")
EMAIL_SMTP_PASS: str = os.environ.get("EMAIL_SMTP_PASS", "")
EMAIL_FROM: str = os.environ.get("EMAIL_FROM", EMAIL_SMTP_USER)

# ── Incremental scraping ──────────────────────────────────────────────────────
LAST_RUN_FILE = DATA_DIR / "last_run.json"   # tracks timestamps per source
