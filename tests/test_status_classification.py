"""Tests for announcement type classification and status derivation."""

import pytest
import sys
from pathlib import Path
from datetime import date, timedelta

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.parsers import TypeClassifier, DateParser


@pytest.fixture
def tc():
    return TypeClassifier()


@pytest.fixture
def dp():
    return DateParser()


class TestTypeClassifier:
    def test_cfp_simple(self, tc):
        assert tc.classify("Call for Papers: AI in Auditing") == "Call for Papers"

    def test_cfp_abbreviation(self, tc):
        assert tc.classify("CFP: Management Science special submission") == "Call for Papers"

    def test_special_issue(self, tc):
        assert tc.classify("Special Issue on Blockchain Accounting") == "Special Issue"

    def test_special_section(self, tc):
        assert tc.classify("Special Section: Tax and Technology") == "Special Issue"

    def test_conference_call(self, tc):
        assert tc.classify("AAA Annual Meeting Call for Papers") == "Conference Call"

    def test_midyear_meeting(self, tc):
        result = tc.classify("Auditing Section Midyear Meeting Submissions")
        assert result == "Conference Call"

    def test_congress(self, tc):
        result = tc.classify("European Accounting Association Annual Congress")
        assert result == "Conference Call"

    def test_other(self, tc):
        result = tc.classify("Faculty Position Opening at University")
        assert result == "Other"

    def test_body_text_used(self, tc):
        # Title alone is vague; body text provides the signal
        result = tc.classify(
            "Accounting Research Opportunity",
            body="We are inviting submissions for a special issue on AI"
        )
        assert result == "Special Issue"

    def test_case_insensitive(self, tc):
        assert tc.classify("CALL FOR PAPERS") == "Call for Papers"
        assert tc.classify("special issue") == "Special Issue"


class TestStatusFromDeadline:
    def test_past_deadline_is_expired(self, dp):
        past = (date.today() - timedelta(days=1)).isoformat()
        assert dp.infer_status(past, past) == "expired"

    def test_near_deadline_is_open(self, dp):
        near = (date.today() + timedelta(days=45)).isoformat()
        assert dp.infer_status(near, near) == "open"

    def test_far_deadline_is_upcoming(self, dp):
        far = (date.today() + timedelta(days=120)).isoformat()
        assert dp.infer_status(far, far) == "upcoming"

    def test_no_deadline_is_unclear(self, dp):
        assert dp.infer_status(None, None) == "unclear"

    def test_raw_only_is_unclear(self, dp):
        assert dp.infer_status(None, "rolling deadline") == "unclear"
