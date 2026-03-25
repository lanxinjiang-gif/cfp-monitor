"""
parsers.py — HTML extraction, venue matching, date parsing, and type classification.

Design:
  - SSRNListingParser: parses the ARN listing page → list of stub records
  - SSRNDetailParser:  parses an individual announcement page → enriched record
  - VenueMatcher:      maps free-text → known venue config entry
  - DateParser:        converts date strings to ISO-8601 with fallback to raw text
  - TypeClassifier:    classifies announcement type from title + body text
"""

from __future__ import annotations

import logging
import re
from datetime import date, datetime
from typing import Optional
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from . import config
from .models import CFPRecord

logger = logging.getLogger(__name__)


# ── Venue matching ────────────────────────────────────────────────────────────

class VenueMatcher:
    """
    Match free-form text against the venue registry defined in config.py.
    Uses a simple longest-match / alias-lookup strategy.
    """

    def match(self, text: str) -> Optional[dict]:
        """
        Returns the first matching venue config entry or None.
        Tries multi-word aliases before single tokens to prefer longer matches.
        """
        if not text:
            return None
        lower = text.lower()
        # Sort aliases longest first so e.g. "aaa auditing section midyear meeting"
        # beats "auditing"
        for alias in sorted(config.VENUE_ALIAS_MAP.keys(), key=len, reverse=True):
            if alias in lower:
                return config.VENUE_ALIAS_MAP[alias]
        return None

    def match_best(self, text: str) -> tuple[Optional[dict], int]:
        """
        Returns (venue, match_count) — how many distinct alias hits were found.
        Useful for scoring confidence.
        """
        if not text:
            return None, 0
        lower = text.lower()
        matches: list[tuple[dict, str]] = []
        for alias, venue in config.VENUE_ALIAS_MAP.items():
            if alias in lower:
                matches.append((venue, alias))
        if not matches:
            return None, 0
        # Return venue with most characters matched (longest alias wins)
        best = max(matches, key=lambda x: len(x[1]))
        return best[0], len(matches)


_venue_matcher = VenueMatcher()


# ── Announcement type classifier ──────────────────────────────────────────────

class TypeClassifier:
    """Classifies an announcement into one of the canonical announcement_type values."""

    TYPES = list(config.ANNOUNCEMENT_TYPE_PATTERNS.keys())

    def classify(self, title: str, body: str = "") -> str:
        combined = (title + " " + body).lower()
        for ann_type, patterns in config.ANNOUNCEMENT_TYPE_PATTERNS.items():
            for pat in patterns:
                if pat in combined:
                    return ann_type
        return "Other"


_type_classifier = TypeClassifier()


# ── Date parser ───────────────────────────────────────────────────────────────

class DateParser:
    """
    Attempt to parse a date string into ISO-8601 (YYYY-MM-DD).
    Returns (iso_date_str, raw_text, is_parsed).
    """

    # Ordered: most specific first
    _FORMATS = [
        "%B %d, %Y",       # January 15, 2025
        "%b %d, %Y",       # Jan 15, 2025
        "%B %d %Y",        # January 15 2025
        "%b %d %Y",        # Jan 15 2025
        "%d %B %Y",        # 15 January 2025
        "%d %b %Y",        # 15 Jan 2025
        "%Y-%m-%d",        # 2025-01-15
        "%m/%d/%Y",        # 01/15/2025
        "%d/%m/%Y",        # 15/01/2025
        "%B %Y",           # January 2025 (day=1 assumed)
        "%b %Y",           # Jan 2025
    ]

    _DATE_FRAGMENT = re.compile(
        r"""
        (?:
            (?:January|February|March|April|May|June|July|August|
               September|October|November|December|
               Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)
            \s+\d{1,2},?\s+\d{4}
        )
        |
        (?:\d{1,2}\s+
            (?:January|February|March|April|May|June|July|August|
               September|October|November|December|
               Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Oct|Nov|Dec)
            \s+\d{4}
        )
        |
        (?:\d{4}-\d{2}-\d{2})
        |
        (?:\d{1,2}/\d{1,2}/\d{4})
        """,
        re.VERBOSE | re.IGNORECASE,
    )

    def parse(self, raw: str) -> tuple[Optional[str], str, bool]:
        """
        Returns (iso_str_or_None, raw_text, successfully_parsed).
        """
        if not raw:
            return None, "", False
        raw = raw.strip()
        # Try to extract a date fragment from surrounding text
        fragment_match = self._DATE_FRAGMENT.search(raw)
        candidate = fragment_match.group(0) if fragment_match else raw

        for fmt in self._FORMATS:
            try:
                dt = datetime.strptime(candidate.strip().rstrip(","), fmt)
                return dt.date().isoformat(), raw, True
            except ValueError:
                continue
        logger.debug("Could not parse date: %r", raw)
        return None, raw, False

    def extract_all_dates(self, text: str) -> list[str]:
        """Extract all ISO dates found in a block of text."""
        results = []
        for m in self._DATE_FRAGMENT.finditer(text):
            iso, _, ok = self.parse(m.group(0))
            if ok and iso:
                results.append(iso)
        return sorted(set(results))

    def infer_status(self, deadline_iso: Optional[str], deadline_raw: Optional[str]) -> str:
        """Derive open/upcoming/expired/unclear from deadline."""
        if deadline_iso:
            try:
                dl = date.fromisoformat(deadline_iso)
                today = date.today()
                if dl < today:
                    return "expired"
                delta = (dl - today).days
                if delta <= 90:
                    return "open"
                return "upcoming"
            except ValueError:
                pass
        if deadline_raw:
            return "unclear"
        return "unclear"


_date_parser = DateParser()


# ── SSRN ARN listing parser ───────────────────────────────────────────────────

class SSRNListingParser:
    """
    Parses the SSRN ARN listing page HTML and returns a list of
    (announcement_url, raw_title, source_page_url) tuples.

    SSRN's ARN page renders announcement rows in a table/list structure.
    We try several selectors in order of specificity, with a broad
    link-scan fallback to survive layout changes.
    """

    # Ordered from most specific to broadest — first non-empty result wins
    _ROW_SELECTORS = [
        "div.abstract-row",
        "tr.abstract-row",
        "div.ssrn-announcement",
        # 2024-era SSRN layout selectors
        "div[class*='announcement']",
        "li[class*='announcement']",
        "article[class*='announcement']",
        "div[class*='abstract']",
        "tr[class*='abstract']",
        # Professional Announcements table rows
        "table.papers tr",
        "table#papers tr",
    ]

    def parse(self, html: str, source_url: str) -> list[dict]:
        """
        Returns a list of stub dicts:
          {url, title, date_posted, source_page}
        """
        soup = BeautifulSoup(html, "html.parser")
        stubs = []

        items: list = []
        for sel in self._ROW_SELECTORS:
            candidates = soup.select(sel)
            if candidates:
                logger.debug("SSRN selector '%s' matched %d item(s)", sel, len(candidates))
                items = candidates
                break

        if not items:
            logger.warning(
                "No known SSRN ARN selectors matched — falling back to link scan on %s",
                source_url,
            )
            items = self._fallback_link_scan(soup, source_url)

        for item in items:
            stub = self._extract_stub(item, source_url)
            if stub:
                stubs.append(stub)

        logger.info("SSRN listing parser found %d stubs from %s", len(stubs), source_url)
        return stubs

    def _extract_stub(self, item: Tag, source_url: str) -> Optional[dict]:
        # Try to find the main link
        link_tag = item.find("a", href=True)
        if not link_tag:
            return None
        href = str(link_tag.get("href", ""))
        if not href:
            return None
        url = urljoin(source_url, href)

        title = link_tag.get_text(strip=True)
        if not title:
            title = item.get_text(separator=" ", strip=True)[:200]

        # Date posted — look for a date near the item
        date_posted_raw = ""
        for tag in item.find_all(["span", "td", "div"], limit=10):
            txt = tag.get_text(strip=True)
            _, raw, ok = _date_parser.parse(txt)
            if ok:
                date_posted_raw = raw
                break

        return {
            "url": url,
            "title": title,
            "date_posted": date_posted_raw,
            "source_page": source_url,
        }

    def _fallback_link_scan(self, soup: BeautifulSoup, source_url: str) -> list[Tag]:
        """
        Last-resort: collect all anchor tags whose href contains
        'ssrn.com' and whose text is non-trivial.  This is intentionally
        broad; venue filtering happens in a later stage.
        """
        results = []
        for a in soup.find_all("a", href=True):
            href = str(a.get("href", ""))
            text = a.get_text(strip=True)
            if len(text) > 20 and ("ssrn" in href.lower() or href.startswith("/")):
                # Wrap in a fake Tag container for uniform handling
                results.append(a)
        return results


# ── SSRN announcement detail parser ──────────────────────────────────────────

class SSRNDetailParser:
    """
    Parses a single SSRN announcement detail page and returns a CFPRecord.
    """

    def parse(self, html: str, url: str, stub: Optional[dict] = None) -> Optional[CFPRecord]:
        soup = BeautifulSoup(html, "html.parser")

        # Remove navigation / boilerplate
        for tag in soup.select("nav, footer, script, style, header"):
            tag.decompose()

        title = self._extract_title(soup, stub)
        if not title:
            logger.debug("No title found for %s — skipping.", url)
            return None

        body_text = self._extract_body(soup)

        # Venue
        venue_info = _venue_matcher.match(title + " " + body_text)
        if not venue_info:
            logger.debug("No venue match for: %s", title[:80])
            # Still create the record; caller can decide to filter
            venue_info = {}

        # Type
        ann_type = _type_classifier.classify(title, body_text)

        # Dates
        deadline_raw = self._extract_deadline_text(soup, body_text)
        deadline_iso, _, dl_parsed = _date_parser.parse(deadline_raw) if deadline_raw else (None, None, False)
        status = _date_parser.infer_status(deadline_iso, deadline_raw)

        # Event date
        event_date = self._extract_event_date(soup, body_text)

        # People
        guest_editors = self._extract_editors(body_text, "guest")
        editors = self._extract_editors(body_text, "editor")

        # Keywords
        keywords = self._extract_keywords(soup, body_text)

        # Subtitle
        subtitle = self._extract_subtitle(soup)

        # Track / section
        track = self._extract_track(soup, body_text)

        # PDF link
        pdf_url = self._find_pdf_link(soup, url)

        # Date posted
        date_posted = stub.get("date_posted") if stub else None
        if not date_posted:
            date_posted = self._extract_posted_date(soup, body_text)

        record = CFPRecord(
            source_type=venue_info.get("type"),
            venue_full_name=venue_info.get("full_name"),
            venue_abbreviation=venue_info.get("abbreviation"),
            announcement_type=ann_type,
            title=title,
            subtitle=subtitle,
            topic_keywords=keywords,
            abstract_or_summary=body_text[:2000] if body_text else None,
            submission_deadline=deadline_iso,
            submission_deadline_raw=deadline_raw,
            event_date_or_publication_timeline=event_date,
            guest_editors=guest_editors,
            editors=editors,
            conference_track_or_section=track,
            publisher_or_association=venue_info.get("publisher") or venue_info.get("association"),
            source_page=stub.get("source_page") if stub else None,
            original_url=url,
            pdf_url=pdf_url,
            date_posted=date_posted,
            status=status,
        )
        return record

    # ── Extraction helpers ────────────────────────────────────────────────────

    def _extract_title(self, soup: BeautifulSoup, stub: Optional[dict]) -> str:
        for sel in ["h1", "h2.title", ".announcement-title", ".paper-title", "title"]:
            tag = soup.select_one(sel)
            if tag:
                t = tag.get_text(strip=True)
                if len(t) > 5:
                    return t
        if stub and stub.get("title"):
            return stub["title"]
        return ""

    def _extract_body(self, soup: BeautifulSoup) -> str:
        for sel in [".abstract-text", ".paper-abstract", "div.abstract", "article", "main", "div.content"]:
            tag = soup.select_one(sel)
            if tag:
                return tag.get_text(separator=" ", strip=True)
        # Fall back to full body text
        body = soup.find("body")
        return body.get_text(separator=" ", strip=True) if body else ""

    def _extract_deadline_text(self, soup: BeautifulSoup, body: str) -> Optional[str]:
        deadline_patterns = [
            r"(?:submission|paper|abstract)\s+deadline[:\s]+([^\n\.]{5,80})",
            r"deadline(?:\s+for\s+\w+)?[:\s]+([^\n\.]{5,80})",
            r"submit(?:ted)?\s+(?:by|before|no\s+later\s+than)[:\s]+([^\n\.]{5,80})",
            r"due\s+(?:date|by)[:\s]+([^\n\.]{5,80})",
        ]
        for pat in deadline_patterns:
            m = re.search(pat, body, re.IGNORECASE)
            if m:
                return m.group(1).strip()
        return None

    def _extract_event_date(self, soup: BeautifulSoup, body: str) -> Optional[str]:
        event_patterns = [
            r"(?:conference|meeting|congress|event)\s+date[s]?[:\s]+([^\n\.]{5,120})",
            r"(?:to\s+be\s+held|taking\s+place)\s+(?:on|in)[:\s]+([^\n\.]{5,120})",
            r"publication\s+(?:date|timeline)[:\s]+([^\n\.]{5,120})",
        ]
        for pat in event_patterns:
            m = re.search(pat, body, re.IGNORECASE)
            if m:
                return m.group(1).strip()
        return None

    def _extract_editors(self, body: str, role: str = "guest") -> list[str]:
        if role == "guest":
            pat = r"(?:guest|special\s+issue)\s+editor[s]?[:\s]+([^\n]{5,300})"
        else:
            pat = r"(?<!guest\s)(?<!special\s)editor[s]?[:\s]+([^\n]{5,300})"
        editors = []
        for m in re.finditer(pat, body, re.IGNORECASE):
            raw = m.group(1).strip()
            # Split on common separators
            parts = re.split(r"\s*[;,]\s*|\s+and\s+", raw)
            for p in parts:
                p = p.strip().rstrip(".")
                if p and len(p) > 3:
                    editors.append(p)
        return list(dict.fromkeys(editors))[:10]  # dedup, cap at 10

    def _extract_keywords(self, soup: BeautifulSoup, body: str) -> list[str]:
        # Look for explicit keyword section
        for pat in [
            r"keywords?[:\s]+([^\n]{5,400})",
            r"topics?\s+include[:\s]+([^\n]{5,400})",
        ]:
            m = re.search(pat, body, re.IGNORECASE)
            if m:
                raw = m.group(1)
                kws = re.split(r"[;,•·\|]", raw)
                return [k.strip().lower() for k in kws if len(k.strip()) > 2][:20]
        return []

    def _extract_subtitle(self, soup: BeautifulSoup) -> Optional[str]:
        for sel in ["h2", ".subtitle", ".sub-title"]:
            tag = soup.select_one(sel)
            if tag:
                t = tag.get_text(strip=True)
                if 5 < len(t) < 300:
                    return t
        return None

    def _extract_track(self, soup: BeautifulSoup, body: str) -> Optional[str]:
        m = re.search(
            r"(?:track|section|stream)[:\s]+([^\n]{5,150})",
            body, re.IGNORECASE
        )
        return m.group(1).strip() if m else None

    def _find_pdf_link(self, soup: BeautifulSoup, base_url: str) -> Optional[str]:
        for a in soup.find_all("a", href=True):
            href = str(a.get("href", ""))
            if href.lower().endswith(".pdf") or "pdf" in href.lower():
                return urljoin(base_url, href)
        return None

    def _extract_posted_date(self, soup: BeautifulSoup, body: str) -> Optional[str]:
        for pat in [
            r"posted[:\s]+([^\n\.]{5,60})",
            r"published[:\s]+([^\n\.]{5,60})",
            r"date[:\s]+([^\n\.]{5,60})",
        ]:
            m = re.search(pat, body, re.IGNORECASE)
            if m:
                _, raw, ok = _date_parser.parse(m.group(1))
                if ok:
                    return raw
        return None


# ── Supplemental page parser ──────────────────────────────────────────────────

class SupplementalPageParser:
    """
    Generic parser for supplemental journal/conference CFP pages.
    Less structured than SSRN; extracts what it can.
    """

    def parse(self, html: str, source_url: str, venue_abbr: Optional[str]) -> list[CFPRecord]:
        soup = BeautifulSoup(html, "html.parser")
        records = []
        venue_info = {}
        if venue_abbr:
            venue_info = config.VENUE_ALIAS_MAP.get(venue_abbr.lower(), {})

        # Look for CFP/special-issue blocks
        body = soup.find("body")
        if not body:
            return records

        text = body.get_text(separator="\n", strip=True)
        blocks = _split_into_cfp_blocks(text)
        for block in blocks:
            ann_type = _type_classifier.classify(block[:200], block)
            if ann_type == "Other":
                continue
            title_line = block.splitlines()[0][:300]
            deadline_raw = None
            deadline_iso = None
            for pat in [
                r"deadline[:\s]+([^\n]{5,80})",
                r"due[:\s]+([^\n]{5,80})",
            ]:
                m = re.search(pat, block, re.IGNORECASE)
                if m:
                    deadline_raw = m.group(1).strip()
                    deadline_iso, _, _ = _date_parser.parse(deadline_raw)
                    break

            status = _date_parser.infer_status(deadline_iso, deadline_raw)

            record = CFPRecord(
                source_type=venue_info.get("type"),
                venue_full_name=venue_info.get("full_name"),
                venue_abbreviation=venue_info.get("abbreviation") or venue_abbr,
                announcement_type=ann_type,
                title=title_line,
                abstract_or_summary=block[:1500],
                submission_deadline=deadline_iso,
                submission_deadline_raw=deadline_raw,
                source_page=source_url,
                original_url=source_url,
                status=status,
                publisher_or_association=venue_info.get("publisher") or venue_info.get("association"),
            )
            records.append(record)
        return records


# ── Utility ───────────────────────────────────────────────────────────────────

def _split_into_cfp_blocks(text: str, min_block_chars: int = 100) -> list[str]:
    """
    Heuristic: split large plain-text body into candidate CFP sections
    by looking for blank-line-separated paragraphs with CFP signal words.
    """
    signal_re = re.compile(
        r"call\s+for|special\s+issue|special\s+section|submission|deadline|cfp",
        re.IGNORECASE,
    )
    blocks = re.split(r"\n{2,}", text)
    return [b.strip() for b in blocks if len(b.strip()) >= min_block_chars and signal_re.search(b)]


class AAAPageParser:
    """
    Parser for the AAA (American Accounting Association) Calls for Papers page.

    URL: https://aaahq.org/Research/Calls-for-Papers

    The AAA page lists CFPs in a structured table / list grouped by section.
    We extract each entry and match it against the venue registry.
    """

    def parse(self, html: str, source_url: str) -> list[CFPRecord]:
        soup = BeautifulSoup(html, "html.parser")
        records: list[CFPRecord] = []

        # AAA page uses either a list of links or a table; try both
        # Each entry is typically an <a> whose href points to the submission page
        for a in soup.find_all("a", href=True):
            text = a.get_text(separator=" ", strip=True)
            if len(text) < 15:
                continue

            ann_type = _type_classifier.classify(text)
            if ann_type == "Other":
                continue

            href = urljoin(source_url, str(a.get("href", "")))
            venue_info = _venue_matcher.match(text) or {}

            # Try to find deadline in surrounding container
            parent = a.parent or a
            parent_text = parent.get_text(separator=" ", strip=True)
            deadline_raw: Optional[str] = None
            deadline_iso: Optional[str] = None
            for pat in [
                r"deadline[:\s]+([^\n\.]{5,80})",
                r"due[:\s]+([^\n\.]{5,80})",
                r"submit(?:ted)?\s+by[:\s]+([^\n\.]{5,80})",
            ]:
                m = re.search(pat, parent_text, re.IGNORECASE)
                if m:
                    deadline_raw = m.group(1).strip()
                    deadline_iso, _, _ = _date_parser.parse(deadline_raw)
                    break

            status = _date_parser.infer_status(deadline_iso, deadline_raw)

            record = CFPRecord(
                source_type=venue_info.get("type"),
                venue_full_name=venue_info.get("full_name"),
                venue_abbreviation=venue_info.get("abbreviation"),
                announcement_type=ann_type,
                title=text[:300],
                submission_deadline=deadline_iso,
                submission_deadline_raw=deadline_raw,
                source_page=source_url,
                original_url=href,
                status=status,
                publisher_or_association=venue_info.get("publisher") or venue_info.get("association"),
            )
            records.append(record)

        logger.info("AAAPageParser extracted %d record(s) from %s", len(records), source_url)
        return records


def is_relevant_announcement(record: CFPRecord) -> bool:
    """
    Hard filter: keep only records that belong to a known venue
    AND have a meaningful announcement type.

    Records with no venue but a very strong type signal (explicit CFP title)
    are allowed through so supplemental parsers don't over-filter.
    """
    has_venue = bool(record.venue_abbreviation or record.venue_full_name)
    if record.announcement_type == "Other":
        return False
    # Always keep venue-matched records
    if has_venue:
        return True
    # For unmatched venues, only keep if title is a strong CFP signal
    title_lower = (record.title or "").lower()
    strong_signals = ["call for papers", "special issue", "cfp", "call for submissions"]
    return any(s in title_lower for s in strong_signals)
