# CFP Monitor

[![Weekly CFP Scrape](https://github.com/lanxinjiang-gif/cfp-monitor/actions/workflows/weekly_scrape.yml/badge.svg)](https://github.com/lanxinjiang-gif/cfp-monitor/actions/workflows/weekly_scrape.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A production-ready Python tool that automatically collects, normalises, stores, and optionally ranks **Calls for Papers, Special Issues, and Conference Calls** for top accounting, information systems, and related journals and conferences.

---

## Table of Contents

1. [Overview](#overview)
2. [Project Structure](#project-structure)
3. [Dependencies](#dependencies)
4. [Setup](#setup)
5. [How to Run](#how-to-run)
6. [Scheduling](#scheduling)
7. [Adding More Venues](#adding-more-venues)
8. [How the Recommendation Mode Works](#how-the-recommendation-mode-works)
9. [Output Schema](#output-schema)
10. [Example Recommendation Output](#example-recommendation-output)
11. [Limitations and Assumptions](#limitations-and-assumptions)

---

## Overview

CFP Monitor crawls the **SSRN Professional Announcements (ARN)** page plus supplemental journal and conference pages, extracts structured metadata for each announcement, deduplicates and stores it in **SQLite**, and exports to **CSV / JSON / Markdown**.

Monitored venues:

| Abbreviation | Full Name |
|---|---|
| JAR | Journal of Accounting Research |
| JAE | Journal of Accounting and Economics |
| TAR | The Accounting Review |
| CAR | Contemporary Accounting Research |
| RAS | Review of Accounting Studies |
| AOS | Accounting, Organizations and Society |
| JAPP | Journal of Accounting and Public Policy |
| AJPT | Auditing: A Journal of Practice & Theory |
| AH | Accounting Horizons |
| Management Science | Management Science (INFORMS) |
| JIS | Journal of Information Systems |
| AAA Audit Midyear | AAA Auditing Section Midyear Meeting |
| EAA | European Accounting Association Annual Congress |
| AAA FARS Midyear | AAA FARS Midyear Meeting |
| AAA AIS Midyear | AAA AIS Midyear Meeting |

---

## Project Structure

```
cfp-monitor/
├── src/
│   ├── __init__.py
│   ├── config.py        # Venue registry, URLs, paths, scoring weights
│   ├── models.py        # CFPRecord, ChangeLogEntry, RecommendationResult, TopicProfile
│   ├── scraper.py       # HTTP layer (requests + optional Playwright)
│   ├── parsers.py       # HTML parsing, venue matching, date/type extraction
│   ├── storage.py       # SQLite persistence + change tracking + search
│   ├── dedupe.py        # Exact fingerprint + fuzzy title deduplication
│   ├── exporters.py     # CSV, JSON, Markdown exporters
│   ├── recommender.py   # Topic-to-CFP scoring and ranking (TF-IDF + venue pref)
│   ├── notifier.py      # Slack + email notification hooks
│   ├── profiles.py      # Named topic profile persistence
│   ├── run_state.py     # Incremental scraping state (last-fetched timestamps)
│   └── main.py          # CLI entry point
├── .github/
│   └── workflows/
│       └── weekly_scrape.yml   # GitHub Actions auto-scrape every Monday
├── scripts/
│   ├── run_weekly.sh    # macOS/Linux convenience script
│   └── run_weekly.bat   # Windows convenience script
├── data/
│   └── accounting_cfps.db   (created on first run)
├── outputs/
│   ├── latest_cfps.csv
│   ├── latest_cfps.json
│   └── weekly_summary.md
├── tests/
│   ├── test_venue_matching.py
│   ├── test_date_extraction.py
│   ├── test_deduplication.py
│   ├── test_status_classification.py
│   ├── test_parsers.py
│   ├── test_recommender.py
│   ├── test_profiles.py      # new in v1.1
│   └── test_storage.py       # new in v1.1
├── pyproject.toml
├── requirements.txt
├── .env.example
├── .gitignore
├── topic.txt.example
├── LICENSE
└── README.md
```

---

## Dependencies

- Python 3.10+
- `requests` — HTTP client
- `beautifulsoup4` + `lxml` — HTML parsing
- `python-dotenv` — environment variable loading
- `pytest` — test runner
- `playwright` _(optional)_ — JavaScript-rendered pages

Install all:

```bash
pip install -r requirements.txt
```

For Playwright support (only needed if SSRN serves JS-rendered content):

```bash
pip install playwright
playwright install chromium
```

---

## Setup

```bash
# 1. Clone / create the project directory
cd cfp-monitor

# 2. Create and activate a virtual environment
python -m venv .venv
source .venv/bin/activate       # macOS/Linux
.venv\Scripts\activate          # Windows

# 3. Install dependencies
pip install -r requirements.txt

# 4. Configure environment
cp .env.example .env
# Edit .env if needed (defaults work out of the box)
```

The `data/` and `outputs/` directories are created automatically on first run.

---

## How to Run

All commands run from the project root:

### Scrape announcements

```bash
python -m src.main scrape
```

This fetches SSRN ARN listing pages, follows each announcement link,
parses and normalises the data, deduplicates, and stores in SQLite.

```bash
# Skip supplemental journal/conference pages
python -m src.main scrape --no-supplemental

# Verbose logging
python -m src.main scrape --verbose
```

### Export to CSV and JSON

```bash
python -m src.main export
```

Writes to `outputs/latest_cfps.csv` and `outputs/latest_cfps.json`.

### Generate Markdown summary

```bash
python -m src.main summary
```

Writes `outputs/weekly_summary.md` with sections:
- New CFPs
- New Special Issues
- New Conference Calls
- Updated Announcements
- Expired Items

### Recommend CFPs for a research topic

```bash
# Inline topic
python -m src.main recommend --topic "AI in auditing, LLM assurance, audit quality"

# From file
python -m src.main recommend --topic-file topic.txt

# Strict mode (only close matches)
python -m src.main recommend --topic "earnings management" --mode strict

# Broad mode with more results
python -m src.main recommend --topic "earnings management" --mode broad --top-n 15

# Include expired opportunities
python -m src.main recommend --topic "audit AI" --include-expired

# Save output to file
python -m src.main recommend --topic "audit AI" --output outputs/my_matches.md
python -m src.main recommend --topic "audit AI" --save-json outputs/my_matches.json
```

### Search stored records

```bash
# Keyword search across title, abstract, and keywords
python -m src.main search --query "earnings management"

# Filter by venue
python -m src.main search --venue JAR

# Filter by type and status
python -m src.main search --type "Special Issue" --status open

# Combined filters
python -m src.main search --venue AJPT --status open

# Include expired items in results
python -m src.main search --query "audit AI" --include-expired

# Export matching results to CSV
python -m src.main search --query "AI" --export outputs/ai_matches.csv
```

### Saved topic profiles

```bash
# Save a topic for repeated use
python -m src.main recommend --topic "AI in auditing" --save-profile ai_auditing

# List all saved profiles
python -m src.main profiles

# Reuse a saved profile
python -m src.main recommend --profile ai_auditing
```

### Other commands

```bash
# Print database statistics
python -m src.main stats

# Re-mark expired records (in case you skipped the scrape step)
python -m src.main expire

# Use a custom database path
python -m src.main --db /path/to/custom.db scrape
```

### Run tests

```bash
pytest tests/ -v
pytest tests/ -v --cov=src
```

---

## Scheduling

### Windows Task Scheduler

Use the included convenience script:

```bat
scripts\run_weekly.bat
scripts\run_weekly.bat --force    # re-fetch all sources
scripts\run_weekly.bat --notify   # send Slack/email after scrape
```

Schedule via Windows Task Scheduler:
- **Program/script:** `C:\Users\jlxle\cfp-monitor\scripts\run_weekly.bat`
- **Start in:** `C:\Users\jlxle\cfp-monitor`
- **Trigger:** Weekly, Monday 07:00

### macOS/Linux cron

```bash
# Make the script executable (one time)
chmod +x scripts/run_weekly.sh

# Add to crontab: run every Monday at 7:00 AM
0 7 * * 1 cd /home/you/cfp-monitor && ./scripts/run_weekly.sh >> logs/cron.log 2>&1
```

### GitHub Actions (built-in)

The workflow `.github/workflows/weekly_scrape.yml` is pre-configured and runs automatically every **Monday at 07:00 UTC**.

To activate it:
1. Push this repository to GitHub
2. Go to **Actions → Weekly CFP Scrape → Enable workflow**
3. (Optional) Add secrets in **Settings → Secrets** for notifications:
   - `SLACK_WEBHOOK_URL`
   - `EMAIL_NOTIFY_TO`, `EMAIL_SMTP_USER`, `EMAIL_SMTP_PASS`

You can also trigger it manually via **Actions → Run workflow** with optional `--force` and `--notify` flags.

Output artifacts (CSV, JSON, Markdown summary) are uploaded to GitHub Actions after each run and retained for 90 days.

---

## Adding More Venues

Open `src/config.py` and append to the `VENUES` list:

```python
{
    "full_name": "Journal of Financial Reporting",
    "abbreviation": "JFR",
    "aliases": [
        "journal of financial reporting", "jfr",
    ],
    "type": "journal",
    "publisher": "AAA",
    "association": "AAA",
},
```

No other code changes are needed. The alias map is rebuilt at import time.

To add a supplemental source URL to monitor directly, append to `SUPPLEMENTAL_SOURCES`:

```python
{
    "name": "JFR Calls",
    "url": "https://aaapubs.org/loi/jfr",
    "venue_abbr": "JFR",
},
```

---

## How the Recommendation Mode Works

The recommender scores each open CFP record against your research topic using
five components (weights are in `config.SCORING_WEIGHTS`):

| Component | Weight | Description |
|---|---|---|
| `topic_overlap` | 35% | Jaccard token similarity between your topic and the CFP text |
| `keyword_match` | 25% | Fraction of your explicit keywords found in the CFP |
| `domain_overlap` | 20% | Accounting / IS domain term alignment |
| `method_overlap` | 10% | Methodological term alignment (archival, regression, LLM, etc.) |
| `deadline_availability` | 10% | Penalises expired / unclear deadlines; rewards near-term open |

**Fit labels:**

| Score | Label |
|---|---|
| ≥ 75 | direct fit |
| 50–74 | plausible fit |
| < 50 | weak fit |

**Modes:**

- `broad` — returns all opportunities scoring ≥ 40 (default)
- `strict` — returns only opportunities scoring ≥ 70; excludes expired

**v1.1 improvements:**
- `topic_overlap` now uses **TF-IDF-inspired weighting** — rare/specific terms
  (e.g., "xbrl", "llm assurance") receive higher weight than common words;
  bigrams receive a 1.5× boost over stop words.
- Optional `--venue-type journal|conference` flag applies a soft +5 pp bonus
  to records matching the preferred type — does not exclude the other type.

The scoring is entirely rule-based and deterministic. No external ML model
is called. The `score_breakdown` field shows each component score for full
transparency.

```bash
# Prefer journal matches
python -m src.main recommend --topic "AI auditing" --venue-type journal

# Prefer conference matches
python -m src.main recommend --topic "AI auditing" --venue-type conference
```

---

## Output Schema

### CFPRecord fields (SQLite / CSV / JSON)

| Field | Type | Description |
|---|---|---|
| `id` | string | UUID primary key |
| `source_type` | string | `journal` or `conference` |
| `venue_full_name` | string | Full venue name |
| `venue_abbreviation` | string | Short abbreviation (e.g., `JAR`) |
| `announcement_type` | string | `Call for Papers`, `Special Issue`, `Conference Call`, `Other` |
| `title` | string | Announcement title |
| `subtitle` | string\|null | Subtitle if present |
| `topic_keywords` | JSON array | Extracted keywords |
| `abstract_or_summary` | string\|null | First 2000 chars of body text |
| `submission_deadline` | string\|null | ISO-8601 date (`YYYY-MM-DD`) |
| `submission_deadline_raw` | string\|null | Original deadline text before parsing |
| `event_date_or_publication_timeline` | string\|null | Conference date or publication timeline |
| `guest_editors` | JSON array | Guest editor names |
| `editors` | JSON array | Editor names |
| `conference_track_or_section` | string\|null | Track name |
| `publisher_or_association` | string\|null | Publisher or association |
| `source_page` | string\|null | URL where the link was found |
| `original_url` | string\|null | Direct URL to the announcement |
| `pdf_url` | string\|null | Direct PDF link |
| `date_posted` | string\|null | Date posted as reported by source |
| `date_scraped` | string | ISO UTC timestamp when scraped |
| `status` | string | `open`, `upcoming`, `expired`, `unclear` |
| `notes` | string\|null | Free-form notes |
| `created_at` | string | First insertion timestamp |
| `updated_at` | string | Last update timestamp |

### ChangeLogEntry fields

| Field | Description |
|---|---|
| `record_id` | Foreign key to `cfp_records.id` |
| `changed_at` | ISO UTC timestamp |
| `field_name` | Name of the changed field |
| `old_value` | Previous value |
| `new_value` | New value |

---

## Example Recommendation Output

```
# Top Matches for Topic: "AI in auditing, LLM assurance, audit quality"

## 1. [AJPT] Special Issue on AI and Auditing Quality

- **Fit score:** 88/100 — _direct fit_
- **Why it matches:** strong topical overlap between your research topic and the CFP text; explicit keyword matches: ai, auditing, audit quality; aligned accounting/IS domain focus; matching methodology: machine learning
- **Possible concern:** no major concerns identified
- **Deadline:** 2026-09-30
- **Status:** open
- **Type:** Call for Papers
- **URL:** https://www.ssrn.com/abstract=1234567
- **Score breakdown:** topic_overlap: 91.0 | keyword_match: 85.0 | domain_overlap: 88.0 | method_overlap: 75.0 | deadline_availability: 100.0

---

## 2. [JAR] Call for Papers: AI and Financial Reporting

- **Fit score:** 72/100 — _plausible fit_
- **Why it matches:** moderate topical overlap with the CFP; explicit keyword matches: ai, audit; aligned accounting/IS domain focus
- **Possible concern:** limited method overlap — topic methodology not explicitly mentioned in CFP
- **Deadline:** 2026-11-15
- **Status:** upcoming
- **Type:** Call for Papers
- **URL:** https://www.ssrn.com/abstract=9876543
- **Score breakdown:** topic_overlap: 68.0 | keyword_match: 70.0 | domain_overlap: 85.0 | method_overlap: 50.0 | deadline_availability: 85.0

---

## 3. [EAA] EAA Annual Congress 2026 — General Track

- **Fit score:** 48/100 — _weak fit_
- **Why it matches:** general relevance based on venue scope and domain terms
- **Possible concern:** few explicit keyword matches — topic may be adjacent rather than central; broad match only
- **Deadline:** 2026-01-15
- **Status:** open
- **Type:** Conference Call
- **URL:** https://www.eaa-online.org/r/annual_congress
- **Score breakdown:** topic_overlap: 32.0 | keyword_match: 40.0 | domain_overlap: 65.0 | method_overlap: 50.0 | deadline_availability: 100.0
```

---

## Limitations and Assumptions

1. **SSRN page structure may change.** SSRN uses ColdFusion and the ARN page layout
   can be updated without notice. If scraping returns empty results, inspect the HTML
   and update the selectors in `parsers.py:SSRNListingParser`.

2. **JavaScript rendering.** SSRN ARN typically renders server-side and works with
   plain HTTP GET. If this changes, set `USE_PLAYWRIGHT=1` in `.env` and install
   Playwright (`pip install playwright && playwright install chromium`).

3. **Recommendation scores are heuristic.** The scoring is keyword- and token-overlap-based.
   It does not use semantic embeddings or understand nuanced topical relationships.
   Treat scores as a helpful filter, not a definitive ranking.

4. **Null fields are never hallucinated.** If a field cannot be extracted, it is stored
   as `null`. Raw text is always preserved in `*_raw` fields before parsing.

5. **Polite scraping.** The tool sleeps `REQUEST_DELAY_SECONDS` (default 2.5s) between
   requests and respects `robots.txt`. Do not reduce the delay aggressively.

6. **Venue matching is string-based.** Venues are matched by alias lookup. Misspellings
   or novel abbreviations in announcement text may not match. Add aliases to `config.py`
   as needed.

7. **Date parsing is best-effort.** Ambiguous or unusual date formats (e.g., "rolling",
   "TBD", "end of year") are stored as `null` ISO with the raw text preserved and
   `status = "unclear"`.

8. **No editorial or acceptance-rate information.** Recommendation scores do not
   reflect editorial fit, acceptance rates, or conference prestige beyond what is
   explicitly stated in the announcement text.
