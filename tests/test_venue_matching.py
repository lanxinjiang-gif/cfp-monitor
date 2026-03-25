"""Tests for venue matching logic."""

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.parsers import VenueMatcher


@pytest.fixture
def matcher():
    return VenueMatcher()


class TestVenueMatcher:
    def test_exact_abbreviation_match(self, matcher):
        result = matcher.match("JAR")
        assert result is not None
        assert result["abbreviation"] == "JAR"
        assert result["full_name"] == "Journal of Accounting Research"

    def test_full_name_match(self, matcher):
        result = matcher.match("Journal of Accounting and Economics")
        assert result is not None
        assert result["abbreviation"] == "JAE"

    def test_case_insensitive(self, matcher):
        assert matcher.match("the accounting review") is not None
        assert matcher.match("THE ACCOUNTING REVIEW") is not None
        assert matcher.match("tar") is not None

    def test_partial_text_match(self, matcher):
        result = matcher.match("We invite papers for the JAR special issue on AI")
        assert result is not None
        assert result["abbreviation"] == "JAR"

    def test_eaa_congress(self, matcher):
        result = matcher.match(
            "Call for Papers: European Accounting Association Annual Congress 2026"
        )
        assert result is not None
        assert result["abbreviation"] == "EAA"
        assert result["type"] == "conference"

    def test_aaa_audit_midyear(self, matcher):
        result = matcher.match("AAA Auditing Section Midyear Meeting 2026")
        assert result is not None
        assert "Audit" in result["abbreviation"] or "auditing" in result["full_name"].lower()

    def test_aos(self, matcher):
        result = matcher.match("Accounting, Organizations and Society special issue")
        assert result is not None
        assert result["abbreviation"] == "AOS"

    def test_no_match(self, matcher):
        result = matcher.match("Completely unrelated text about cooking recipes")
        assert result is None

    def test_management_science(self, matcher):
        result = matcher.match("Management Science invites submissions")
        assert result is not None
        assert "Management Science" in result["full_name"]

    def test_jis(self, matcher):
        result = matcher.match("Journal of Information Systems call for papers")
        assert result is not None
        assert result["abbreviation"] == "JIS"

    def test_match_best_returns_count(self, matcher):
        venue, count = matcher.match_best("JAR JAE special issue accounting")
        assert venue is not None
        assert count >= 1

    def test_empty_string(self, matcher):
        assert matcher.match("") is None
        assert matcher.match(None) is None

    def test_ajpt_aliases(self, matcher):
        for alias in ["AJPT", "Auditing: A Journal of Practice & Theory",
                      "Auditing a journal of practice and theory"]:
            result = matcher.match(alias)
            assert result is not None, f"Failed to match alias: {alias}"
            assert result["abbreviation"] == "AJPT"

    def test_fars_midyear(self, matcher):
        result = matcher.match("AAA FARS Midyear Meeting submission call")
        assert result is not None
        assert "FARS" in result["abbreviation"]
