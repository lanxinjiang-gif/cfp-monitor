"""Tests for date parsing and status inference."""

import pytest
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.parsers import DateParser


@pytest.fixture
def dp():
    return DateParser()


class TestDateParser:
    def test_full_date_long_month(self, dp):
        iso, raw, ok = dp.parse("January 15, 2026")
        assert ok
        assert iso == "2026-01-15"

    def test_abbreviated_month(self, dp):
        iso, raw, ok = dp.parse("Feb 28, 2025")
        assert ok
        assert iso == "2025-02-28"

    def test_iso_format(self, dp):
        iso, raw, ok = dp.parse("2025-09-30")
        assert ok
        assert iso == "2025-09-30"

    def test_day_first_format(self, dp):
        iso, raw, ok = dp.parse("15 March 2026")
        assert ok
        assert iso == "2026-03-15"

    def test_month_year_only(self, dp):
        iso, raw, ok = dp.parse("June 2026")
        assert ok
        assert iso == "2026-06-01"

    def test_date_in_sentence(self, dp):
        iso, raw, ok = dp.parse("Submission deadline: March 31, 2026")
        assert ok
        assert iso == "2026-03-31"

    def test_unparseable_raw_text(self, dp):
        iso, raw, ok = dp.parse("Rolling deadline (see journal website)")
        assert not ok
        assert iso is None
        assert raw == "Rolling deadline (see journal website)"

    def test_empty_string(self, dp):
        iso, raw, ok = dp.parse("")
        assert not ok
        assert iso is None

    def test_extract_all_dates(self, dp):
        text = "Submit by March 15, 2026 or April 30, 2026"
        dates = dp.extract_all_dates(text)
        assert "2026-03-15" in dates
        assert "2026-04-30" in dates

    def test_status_expired(self, dp):
        past = (date.today() - timedelta(days=5)).isoformat()
        assert dp.infer_status(past, None) == "expired"

    def test_status_open(self, dp):
        near_future = (date.today() + timedelta(days=30)).isoformat()
        assert dp.infer_status(near_future, None) == "open"

    def test_status_upcoming(self, dp):
        far_future = (date.today() + timedelta(days=200)).isoformat()
        assert dp.infer_status(far_future, None) == "upcoming"

    def test_status_unclear_no_date(self, dp):
        assert dp.infer_status(None, "TBD") == "unclear"
        assert dp.infer_status(None, None) == "unclear"

    def test_slash_format(self, dp):
        iso, raw, ok = dp.parse("12/31/2025")
        assert ok
        assert "2025" in iso
