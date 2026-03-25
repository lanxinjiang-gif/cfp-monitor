"""Tests for the recommendation / topic-matching engine."""

import pytest
import sys
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))

from src.models import CFPRecord
from src.recommender import Recommender, TopicParser, CFPScorer


def _make_record(
    title,
    venue="JAR",
    summary="",
    keywords=None,
    deadline_offset_days=60,
    status="open",
):
    deadline = (date.today() + timedelta(days=deadline_offset_days)).isoformat()
    return CFPRecord(
        title=title,
        venue_abbreviation=venue,
        venue_full_name=f"Test Journal {venue}",
        announcement_type="Call for Papers",
        abstract_or_summary=summary or title,
        topic_keywords=keywords or [],
        submission_deadline=deadline if deadline_offset_days > 0 else None,
        status=status,
    )


@pytest.fixture
def sample_records():
    return [
        _make_record(
            "Special Issue on AI and Auditing Quality",
            venue="AJPT",
            summary="We invite research on artificial intelligence, machine learning, "
                    "and large language models applied to auditing and assurance. "
                    "Topics: audit quality, LLM, AI, automation.",
            keywords=["ai", "auditing", "machine learning", "assurance"],
        ),
        _make_record(
            "Special Issue on Earnings Management and Disclosure",
            venue="JAR",
            summary="Papers on accruals, earnings manipulation, voluntary disclosure, "
                    "and financial reporting quality.",
            keywords=["earnings management", "accruals", "disclosure"],
        ),
        _make_record(
            "Call for Papers: Blockchain in Accounting",
            venue="AOS",
            summary="Exploring distributed ledger technology, smart contracts, and "
                    "accounting information systems.",
            keywords=["blockchain", "distributed ledger", "ais"],
        ),
        _make_record(
            "Conference Call: EAA Annual Congress 2026",
            venue="EAA",
            summary="General accounting research across all topics.",
            keywords=["accounting", "financial reporting"],
        ),
        _make_record(
            "Expired: Old Tax Research Call",
            venue="JAPP",
            summary="Tax compliance, taxation, corporate tax avoidance.",
            keywords=["tax", "compliance"],
            deadline_offset_days=-30,
            status="expired",
        ),
    ]


class TestTopicParser:
    def test_parses_keywords_from_comma_list(self):
        tp = TopicParser()
        profile = tp.parse("AI in auditing, LLM assurance, audit quality")
        assert "ai in auditing" in profile.keywords or any("audit" in k for k in profile.keywords)

    def test_domain_terms_identified(self):
        tp = TopicParser()
        profile = tp.parse("audit quality earnings management disclosure")
        assert len(profile.domain_terms) >= 1

    def test_method_terms_identified(self):
        tp = TopicParser()
        profile = tp.parse("archival research using regression analysis and event study")
        assert any(m in ("archival", "regression", "event study") for m in profile.method_terms)

    def test_all_tokens_non_empty(self):
        tp = TopicParser()
        profile = tp.parse("AI in auditing")
        assert len(profile.all_tokens) > 0


class TestCFPScorer:
    def test_high_score_for_direct_match(self):
        scorer = CFPScorer()
        tp = TopicParser()
        profile = tp.parse("AI in auditing, machine learning, large language models, audit quality")
        record = _make_record(
            "Special Issue on AI and Auditing",
            summary="artificial intelligence machine learning large language models auditing assurance audit quality"
        )
        score, breakdown = scorer.score(record, profile)
        assert score > 50, f"Expected score > 50, got {score}"

    def test_low_score_for_unrelated(self):
        scorer = CFPScorer()
        tp = TopicParser()
        profile = tp.parse("AI in auditing LLM")
        record = _make_record(
            "Special Issue on Tax Avoidance and Transfer Pricing",
            summary="corporate tax planning tax avoidance transfer pricing BEPS"
        )
        score, breakdown = scorer.score(record, profile)
        assert score < 70, f"Expected score < 70, got {score}"

    def test_expired_record_deadline_score_zero(self):
        scorer = CFPScorer()
        tp = TopicParser()
        profile = tp.parse("auditing AI")
        record = _make_record("AI in Auditing", status="expired", deadline_offset_days=-10)
        _, breakdown = scorer.score(record, profile)
        assert breakdown["deadline_availability"] == 0.0

    def test_score_breakdown_keys(self):
        scorer = CFPScorer()
        tp = TopicParser()
        profile = tp.parse("earnings management")
        record = _make_record("earnings management research")
        _, breakdown = scorer.score(record, profile)
        expected_keys = {"topic_overlap", "keyword_match", "domain_overlap",
                         "method_overlap", "deadline_availability"}
        assert set(breakdown.keys()) == expected_keys


class TestRecommender:
    def test_returns_sorted_by_score(self, sample_records):
        rec = Recommender()
        results = rec.recommend(
            "AI in auditing machine learning large language models",
            sample_records,
            mode="broad",
        )
        assert len(results) >= 1
        scores = [r.fit_score for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_ai_auditing_topic_matches_ajpt(self, sample_records):
        rec = Recommender()
        results = rec.recommend(
            "AI in auditing, LLM assurance, audit quality",
            sample_records,
            mode="broad",
        )
        top_venues = [r.venue for r in results[:3]]
        assert "AJPT" in top_venues, f"Expected AJPT in top 3 but got {top_venues}"

    def test_strict_mode_filters_lower_scores(self, sample_records):
        rec = Recommender()
        broad = rec.recommend("auditing AI", sample_records, mode="broad")
        strict = rec.recommend("auditing AI", sample_records, mode="strict")
        assert len(strict) <= len(broad)
        if strict:
            assert all(r.fit_score >= 70 for r in strict)

    def test_expired_excluded_from_strict_mode(self, sample_records):
        rec = Recommender()
        results = rec.recommend("tax compliance", sample_records, mode="strict")
        for r in results:
            assert r.record.status != "expired"

    def test_fit_labels_assigned(self, sample_records):
        rec = Recommender()
        results = rec.recommend("AI auditing LLM", sample_records, mode="broad")
        for r in results:
            assert r.fit_label in ("direct fit", "plausible fit", "weak fit")

    def test_ranks_sequential(self, sample_records):
        rec = Recommender()
        results = rec.recommend("accounting research", sample_records, mode="broad")
        for i, r in enumerate(results, start=1):
            assert r.rank == i

    def test_why_it_matches_not_empty(self, sample_records):
        rec = Recommender()
        results = rec.recommend("auditing AI", sample_records, mode="broad")
        for r in results:
            assert r.why_it_matches

    def test_empty_records_returns_empty(self):
        rec = Recommender()
        results = rec.recommend("AI auditing", [], mode="broad")
        assert results == []

    def test_top_n_respected(self, sample_records):
        rec = Recommender()
        results = rec.recommend("accounting", sample_records, mode="broad", top_n=2)
        assert len(results) <= 2
