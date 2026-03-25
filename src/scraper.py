"""
scraper.py — HTTP fetching layer for CFP Monitor.

Responsibilities:
  - Fetch SSRN ARN and supplemental source pages
  - Respect robots.txt
  - Retry with exponential back-off
  - Return raw HTML; parsers.py handles the extraction

Playwright fallback is available if a page requires JavaScript.
Set USE_PLAYWRIGHT=1 in your .env to enable it (requires extra install).
"""

from __future__ import annotations

import logging
import time
from typing import Optional
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import config

logger = logging.getLogger(__name__)

# ── Session factory ───────────────────────────────────────────────────────────

def _build_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=config.MAX_RETRIES,
        backoff_factor=config.BACKOFF_FACTOR,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=["GET", "HEAD"],
        raise_on_status=False,
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    session.headers.update(
        {
            "User-Agent": config.USER_AGENT,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
        }
    )
    return session


# ── Robots.txt cache ─────────────────────────────────────────────────────────

_robots_cache: dict[str, RobotFileParser] = {}


def _robots_allowed(session: requests.Session, url: str) -> bool:
    if not config.RESPECT_ROBOTS_TXT:
        return True
    parsed = urlparse(url)
    robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
    if robots_url not in _robots_cache:
        rp = RobotFileParser()
        rp.set_url(robots_url)
        try:
            resp = session.get(robots_url, timeout=10)
            rp.parse(resp.text.splitlines())
        except Exception as exc:
            logger.debug("Could not fetch robots.txt for %s: %s", robots_url, exc)
            rp.parse([])  # allow all if unreachable
        _robots_cache[robots_url] = rp
    return _robots_cache[robots_url].can_fetch(config.USER_AGENT, url)


# ── Core fetch ────────────────────────────────────────────────────────────────

def fetch_page(url: str, session: Optional[requests.Session] = None, delay: bool = True) -> Optional[str]:
    """
    Fetch a single URL and return the HTML body as a string.
    Returns None on unrecoverable failure.
    """
    if session is None:
        session = _build_session()

    if not _robots_allowed(session, url):
        logger.warning("robots.txt disallows: %s — skipping", url)
        return None

    if delay:
        time.sleep(config.REQUEST_DELAY_SECONDS)

    try:
        resp = session.get(url, timeout=config.REQUEST_TIMEOUT)
        resp.raise_for_status()
        logger.debug("Fetched %s (%d bytes)", url, len(resp.content))
        return resp.text
    except requests.HTTPError as exc:
        logger.error("HTTP error fetching %s: %s", url, exc)
    except requests.ConnectionError as exc:
        logger.error("Connection error fetching %s: %s", url, exc)
    except requests.Timeout:
        logger.error("Timeout fetching %s", url)
    except Exception as exc:
        logger.error("Unexpected error fetching %s: %s", url, exc)
    return None


def fetch_page_playwright(url: str) -> Optional[str]:
    """
    Playwright-based fallback for JavaScript-rendered pages.
    Requires: pip install playwright && playwright install chromium
    Activated by USE_PLAYWRIGHT=1 in environment.
    """
    try:
        from playwright.sync_api import sync_playwright  # type: ignore
    except ImportError:
        logger.error(
            "Playwright not installed. Run: pip install playwright && playwright install chromium"
        )
        return None

    logger.info("Using Playwright to fetch: %s", url)
    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        page = browser.new_page(
            user_agent=config.USER_AGENT,
            extra_http_headers={"Accept-Language": "en-US,en;q=0.5"},
        )
        try:
            page.goto(url, wait_until="networkidle", timeout=45_000)
            html = page.content()
        except Exception as exc:
            logger.error("Playwright error on %s: %s", url, exc)
            html = None
        finally:
            browser.close()
    return html


# ── SSRN ARN scraper ─────────────────────────────────────────────────────────

class SSRNScraper:
    """
    Crawls SSRN Professional Announcements (ARN) pages and collects
    raw HTML for each announcement found.

    The ARN page is ColdFusion-rendered; it typically returns full HTML
    from a simple GET request, so Playwright is not needed by default.
    """

    def __init__(self):
        self.session = _build_session()
        self._use_playwright = _env_flag("USE_PLAYWRIGHT")

    def _fetch(self, url: str) -> Optional[str]:
        if self._use_playwright:
            return fetch_page_playwright(url)
        html = fetch_page(url, session=self.session)
        if html is None and not self._use_playwright:
            logger.info("Static fetch failed; retrying with Playwright.")
            html = fetch_page_playwright(url)
        return html

    def get_announcement_list_pages(self) -> list[str]:
        """
        Return a list of (url, html) tuples covering the ARN listing pages.
        Handles pagination up to config.MAX_PAGES_PER_RUN.
        """
        pages: list[tuple[str, str]] = []
        url = config.SSRN_ARN_URL
        seen: set[str] = set()

        for page_num in range(1, config.MAX_PAGES_PER_RUN + 1):
            if url in seen:
                break
            seen.add(url)
            logger.info("Fetching ARN listing page %d: %s", page_num, url)
            html = self._fetch(url)
            if not html:
                logger.warning("No content from %s — stopping pagination.", url)
                break
            pages.append((url, html))

            # Detect next-page link (parsers.py extracts it; we do a quick check here)
            next_url = _find_next_page_url(html, url)
            if not next_url or next_url in seen:
                break
            url = next_url

        logger.info("Collected %d ARN listing page(s).", len(pages))
        return pages

    def get_announcement_detail(self, url: str) -> Optional[str]:
        """Fetch a single announcement detail page."""
        logger.debug("Fetching announcement detail: %s", url)
        return self._fetch(url)

    def get_supplemental_pages(self) -> list[tuple[str, str, Optional[str]]]:
        """
        Fetch each supplemental source page.
        Returns list of (url, html, venue_abbr) tuples.
        """
        results = []
        for source in config.SUPPLEMENTAL_SOURCES:
            url = source["url"]
            logger.info("Fetching supplemental source: %s (%s)", source["name"], url)
            html = self._fetch(url)
            if html:
                results.append((url, html, source.get("venue_abbr")))
            else:
                logger.warning("Could not fetch supplemental source: %s", url)
        return results


# ── Helpers ───────────────────────────────────────────────────────────────────

def _find_next_page_url(html: str, base_url: str) -> Optional[str]:
    """
    Quick scan for a pagination 'next' link without full BeautifulSoup parsing.
    Delegates to parsers.py in normal flow; this is a lightweight check.
    """
    import re
    # Common patterns: rel="next", text "Next", ">" etc.
    patterns = [
        r'<a[^>]+rel=["\']next["\'][^>]*href=["\']([^"\']+)["\']',
        r'href=["\']([^"\']+)["\'][^>]*rel=["\']next["\']',
        r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(?:Next|&gt;|»)\s*</a>',
    ]
    for pat in patterns:
        m = re.search(pat, html, re.IGNORECASE)
        if m:
            return urljoin(base_url, m.group(1))
    return None


def _env_flag(name: str) -> bool:
    import os
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes")


def make_absolute_url(href: str, base_url: str) -> str:
    """Resolve a potentially relative URL against a base."""
    return urljoin(base_url, href)
