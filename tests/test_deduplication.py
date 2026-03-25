"""Tests for deduplication logic."""

import pytest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.dedupe import deduplicate, title_similarity, record_similarity, _merge
from src.models import CFPRecord


def _make(title, venue="JAR", deadline=None, status="open", summary=""):
    return CFPRecord(
        title=title,
        venue_abbreviation=venue,
        venue_full_name=f"Journal of {venue}",
        announcement_type="Call for Papers",
        submission_deadline=deadline,
        status=status,
        abstract_or_summary=summary,
    )


class TestTitleSimilarity:
    def test_identical_titles(self):
        assert title_similarity("AI in auditing research", "AI in auditing research") == 1.0

    def test_completely_different(self):
        sim = title_similarity("audit quality earnings", "blockchain technology fintech")
        assert sim < 0.15

    def test_partial_overlap(self):
        sim = title_similarity(
            "Special Issue on AI in Auditing",
            "Special Issue: Artificial Intelligence and Auditing"
        )
        assert sim > 0.3

    def test_empty_strings(self):
        assert title_similarity("", "some text") == 0.0


class TestRecordSimilarity:
    def test_same_venue_similar_title(self):
        # "AI in Auditing" appears in both — Jaccard is low because of differing
        # prefix tokens ("call", "papers" vs "special", "issue", "research"),
        # but should be non-zero.
        r1 = _make("Call for Papers: AI in Auditing", venue="AJPT")
        r2 = _make("Special Issue: AI in Auditing Research", venue="AJPT")
        sim = record_similarity(r1, r2)
        assert sim > 0.05

    def test_different_venues_returns_zero(self):
        r1 = _make("AI in Auditing", venue="JAR")
        r2 = _make("AI in Auditing", venue="TAR")
        assert record_similarity(r1, r2) == 0.0

    def test_unknown_venues_allow_similarity(self):
        r1 = _make("AI in Auditing", venue="")
        r2 = _make("AI in Auditing", venue="")
        sim = record_similarity(r1, r2)
        assert sim == 1.0


class TestDeduplicate:
    def test_removes_exact_duplicate(self):
        r1 = _make("AI in Auditing Call for Papers", "AJPT", "2026-06-01")
        r2 = _make("AI in Auditing Call for Papers", "AJPT", "2026-06-01")
        result = deduplicate([r1, r2])
        assert len(result) == 1

    def test_keeps_distinct_records(self):
        r1 = _make("AI in Auditing", "AJPT", "2026-06-01")
        r2 = _make("Blockchain in Accounting", "JAR", "2026-09-01")
        r3 = _make("Earnings Management Survey", "TAR", "2026-12-01")
        result = deduplicate([r1, r2, r3])
        assert len(result) == 3

    def test_merges_fuzzy_duplicates(self):
        r1 = _make("Special Issue on AI in Auditing Practice", "AJPT")
        r2 = _make("Special Issue: AI in Auditing Practice and Theory", "AJPT")
        result = deduplicate([r1, r2], similarity_threshold=0.45)
        assert len(result) == 1

    def test_empty_list(self):
        assert deduplicate([]) == []

    def test_single_record(self):
        r = _make("Unique CFP", "JAR")
        assert len(deduplicate([r])) == 1


class TestMerge:
    def test_merge_fills_null_fields(self):
        primary = _make("AI in Auditing", "JAR", deadline=None)
        secondary = _make("AI in Auditing", "JAR", deadline="2026-06-01")
        merged = _merge(primary, secondary)
        assert merged.submission_deadline == "2026-06-01"

    def test_merge_prefers_primary_non_null(self):
        primary = _make("AI in Auditing", "JAR")
        primary.abstract_or_summary = "Primary abstract"
        secondary = _make("AI in Auditing", "JAR")
        secondary.abstract_or_summary = "Secondary abstract"
        merged = _merge(primary, secondary)
        assert merged.abstract_or_summary == "Primary abstract"

    def test_merge_combines_keywords(self):
        primary = _make("AI", "JAR")
        primary.topic_keywords = ["ai", "auditing"]
        secondary = _make("AI", "JAR")
        secondary.topic_keywords = ["machine learning", "auditing"]
        merged = _merge(primary, secondary)
        assert "ai" in merged.topic_keywords
        assert "machine learning" in merged.topic_keywords
        assert merged.topic_keywords.count("auditing") == 1  # deduped

    def test_merge_status_prefers_informative(self):
        primary = _make("AI", "JAR", status="unclear")
        secondary = _make("AI", "JAR", status="open")
        merged = _merge(primary, secondary)
        assert merged.status == "open"
