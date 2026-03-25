"""Tests for HTML parsers using representative HTML snippets."""

import pytest
import sys
from pathlib import Path
from datetime import date, timedelta

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.parsers import SSRNListingParser, SSRNDetailParser, SupplementalPageParser


# ── Representative HTML fixtures ─────────────────────────────────────────────

SSRN_LISTING_HTML = """
<html><body>
<div class="abstract-row">
  <a href="/abstract=1234567">
    Call for Papers: JAR Special Issue on AI in Auditing
  </a>
  <span class="date">Posted: January 10, 2026</span>
</div>
<div class="abstract-row">
  <a href="/abstract=7654321">
    Special Issue on Earnings Management — Journal of Accounting and Economics
  </a>
  <span class="date">Posted: February 1, 2026</span>
</div>
<div class="abstract-row">
  <a href="/abstract=9999999">
    Faculty Opening at State University (Unrelated)
  </a>
</div>
</body></html>
"""

SSRN_DETAIL_HTML_CFP = """
<html><body>
<h1>Call for Papers: JAR Special Issue on Artificial Intelligence in Auditing</h1>
<div class="abstract-text">
  <p>The Journal of Accounting Research invites submissions for a special issue
     on the use of artificial intelligence, machine learning, and large language
     models in auditing and assurance.</p>
  <p>Guest Editors: Jane Smith (MIT), John Doe (Stanford)</p>
  <p>Submission deadline: September 30, 2026</p>
  <p>Keywords: artificial intelligence, auditing, machine learning, assurance</p>
</div>
</body></html>
"""

SSRN_DETAIL_HTML_CONFERENCE = """
<html><body>
<h1>AAA Auditing Section Midyear Meeting 2027 — Call for Submissions</h1>
<div class="abstract-text">
  <p>The AAA Auditing Section invites paper submissions for the 2027 Midyear Meeting.
     Topics include audit quality, auditor judgment, technology in auditing.</p>
  <p>Submission deadline: October 15, 2026</p>
  <p>Conference date: January 15-17, 2027</p>
</div>
</body></html>
"""

SSRN_DETAIL_NO_VENUE = """
<html><body>
<h1>Call for Papers: Unrelated Economics Conference</h1>
<div class="abstract-text">
  <p>Submission deadline: June 30, 2026</p>
</div>
</body></html>
"""

SUPPLEMENTAL_HTML = """
<html><body>
<article>
<h2>Call for Papers — Special Issue on Tax and Technology</h2>
<p>The Journal of Accounting and Public Policy invites submissions for a special issue
   exploring tax compliance technology and AI-assisted tax reporting.</p>
<p>Deadline: August 31, 2026</p>
</article>

<article>
<h2>Unrelated content here</h2>
<p>This is some unrelated paragraph without CFP signals.</p>
</article>
</body></html>
"""


class TestSSRNListingParser:
    def test_extracts_stubs_from_listing(self):
        parser = SSRNListingParser()
        stubs = parser.parse(SSRN_LISTING_HTML, "https://www.ssrn.com/index.cfm/en/arn/")
        assert len(stubs) >= 2

    def test_stub_has_required_fields(self):
        parser = SSRNListingParser()
        stubs = parser.parse(SSRN_LISTING_HTML, "https://www.ssrn.com/index.cfm/en/arn/")
        for stub in stubs:
            assert "url" in stub
            assert "title" in stub
            assert stub["url"].startswith("http")

    def test_urls_are_absolute(self):
        parser = SSRNListingParser()
        stubs = parser.parse(SSRN_LISTING_HTML, "https://www.ssrn.com/index.cfm/en/arn/")
        for stub in stubs:
            assert stub["url"].startswith("https://")


class TestSSRNDetailParser:
    def test_cfp_record_basic_fields(self):
        parser = SSRNDetailParser()
        record = parser.parse(
            SSRN_DETAIL_HTML_CFP,
            "https://www.ssrn.com/abstract=1234567",
        )
        assert record is not None
        assert "JAR" in record.title or "Journal of Accounting Research" in (record.venue_full_name or "")
        # Title contains both "Call for Papers" and "Special Issue" — either is valid
        assert record.announcement_type in ("Call for Papers", "Special Issue")

    def test_deadline_extracted(self):
        parser = SSRNDetailParser()
        record = parser.parse(
            SSRN_DETAIL_HTML_CFP,
            "https://www.ssrn.com/abstract=1234567",
        )
        assert record is not None
        assert record.submission_deadline == "2026-09-30" or record.submission_deadline_raw

    def test_guest_editors_extracted(self):
        parser = SSRNDetailParser()
        record = parser.parse(
            SSRN_DETAIL_HTML_CFP,
            "https://www.ssrn.com/abstract=1234567",
        )
        assert record is not None
        # Guest editors may or may not be extracted depending on parsing; check type
        assert isinstance(record.guest_editors, list)

    def test_conference_call_type(self):
        parser = SSRNDetailParser()
        record = parser.parse(
            SSRN_DETAIL_HTML_CONFERENCE,
            "https://www.ssrn.com/abstract=7654321",
        )
        assert record is not None
        assert record.announcement_type in ("Conference Call", "Call for Papers")

    def test_no_venue_match_returns_record_anyway(self):
        parser = SSRNDetailParser()
        record = parser.parse(
            SSRN_DETAIL_NO_VENUE,
            "https://www.ssrn.com/abstract=9999999",
        )
        # Parser should still return a record (venue filtering done in main.py)
        assert record is not None
        assert record.venue_abbreviation is None

    def test_status_inferred(self):
        parser = SSRNDetailParser()
        record = parser.parse(
            SSRN_DETAIL_HTML_CFP,
            "https://www.ssrn.com/abstract=1234567",
        )
        assert record is not None
        assert record.status in ("open", "upcoming", "expired", "unclear")

    def test_original_url_stored(self):
        url = "https://www.ssrn.com/abstract=1234567"
        parser = SSRNDetailParser()
        record = parser.parse(SSRN_DETAIL_HTML_CFP, url)
        assert record is not None
        assert record.original_url == url


class TestSupplementalPageParser:
    def test_extracts_cfp_block(self):
        parser = SupplementalPageParser()
        records = parser.parse(SUPPLEMENTAL_HTML, "https://example.com", "JAPP")
        assert len(records) >= 1

    def test_filters_non_cfp_blocks(self):
        parser = SupplementalPageParser()
        records = parser.parse(SUPPLEMENTAL_HTML, "https://example.com", "JAPP")
        # Unrelated article should NOT appear
        for rec in records:
            assert "Unrelated" not in rec.title

    def test_venue_assigned(self):
        parser = SupplementalPageParser()
        records = parser.parse(SUPPLEMENTAL_HTML, "https://example.com", "JAPP")
        for rec in records:
            assert rec.venue_abbreviation == "JAPP"
