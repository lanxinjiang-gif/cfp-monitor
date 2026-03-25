"""
tests/test_storage.py — Tests for the SQLite storage layer (storage.py).

Uses an in-memory SQLite database (tmp_path fixture) for isolation.
"""

import tempfile
from pathlib import Path

import pytest

from src.models import CFPRecord
from src.storage import CFPStorage


# ── Fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture()
def db_path(tmp_path) -> Path:
    return tmp_path / "test_cfps.db"


@pytest.fixture()
def storage(db_path) -> CFPStorage:
    return CFPStorage(db_path=db_path)


def _make_record(**kwargs) -> CFPRecord:
    defaults = dict(
        venue_abbreviation="JAR",
        venue_full_name="Journal of Accounting Research",
        source_type="journal",
        announcement_type="Call for Papers",
        title="Test CFP: Earnings Management",
        abstract_or_summary="A call for papers on earnings management and accruals.",
        submission_deadline="2027-06-30",
        status="open",
        original_url="https://example.com/cfp1",
    )
    defaults.update(kwargs)
    return CFPRecord(**defaults)


# ── Initialisation ────────────────────────────────────────────────────────────

class TestStorageInit:
    def test_creates_database_file(self, db_path, storage):
        assert db_path.exists()

    def test_creates_cfp_records_table(self, storage):
        from src.storage import _connect
        with _connect(storage.db_path) as conn:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
        assert "cfp_records" in tables
        assert "change_log" in tables


# ── Upsert (insert + update) ──────────────────────────────────────────────────

class TestUpsert:
    def test_insert_new_record(self, storage):
        rec = _make_record()
        _id, is_new = storage.upsert(rec)
        assert is_new is True
        assert _id == rec.id

    def test_duplicate_fingerprint_not_inserted_twice(self, storage):
        rec = _make_record()
        storage.upsert(rec)
        _, is_new = storage.upsert(rec)
        assert is_new is False

    def test_stats_count_after_insert(self, storage):
        storage.upsert(_make_record(title="CFP A"))
        storage.upsert(_make_record(title="CFP B", original_url="https://example.com/cfp2"))
        assert storage.stats()["total"] == 2

    def test_update_logs_change(self, storage):
        rec = _make_record()
        storage.upsert(rec)

        # Mutate a tracked field
        rec2 = _make_record(
            title=rec.title,  # same fingerprint
            submission_deadline="2027-12-31",
        )
        _, is_new = storage.upsert(rec2)
        assert is_new is False

        changes = storage.get_change_log(rec.id)
        fields_changed = {c.field_name for c in changes}
        assert "submission_deadline" in fields_changed


# ── get_all ───────────────────────────────────────────────────────────────────

class TestGetAll:
    def test_returns_all_records(self, storage):
        for i in range(3):
            storage.upsert(_make_record(title=f"CFP {i}", original_url=f"https://x.com/{i}"))
        assert len(storage.get_all()) == 3

    def test_exclude_expired_by_default(self, storage):
        storage.upsert(_make_record(title="Open", original_url="https://x.com/open", status="open"))
        storage.upsert(_make_record(title="Expired", original_url="https://x.com/exp", status="expired"))
        records = storage.get_all(include_expired=False)
        statuses = {r.status for r in records}
        assert "expired" not in statuses

    def test_include_expired_when_requested(self, storage):
        storage.upsert(_make_record(title="Open", original_url="https://x.com/o"))
        storage.upsert(_make_record(title="Expired", original_url="https://x.com/e", status="expired"))
        records = storage.get_all(include_expired=True)
        assert len(records) == 2


# ── get_by_status / get_by_venue ─────────────────────────────────────────────

class TestGetByFilter:
    def test_get_by_status(self, storage):
        storage.upsert(_make_record(title="A", original_url="https://x.com/a", status="open"))
        storage.upsert(_make_record(title="B", original_url="https://x.com/b", status="upcoming"))
        open_records = storage.get_by_status("open")
        assert all(r.status == "open" for r in open_records)

    def test_get_by_venue(self, storage):
        storage.upsert(_make_record(title="JAR Record", venue_abbreviation="JAR"))
        storage.upsert(_make_record(
            title="AJPT Record",
            original_url="https://x.com/ajpt",
            venue_abbreviation="AJPT",
        ))
        jar = storage.get_by_venue("JAR")
        assert all(r.venue_abbreviation == "JAR" for r in jar)


# ── search ────────────────────────────────────────────────────────────────────

class TestSearch:
    def test_search_by_keyword_in_title(self, storage):
        storage.upsert(_make_record(title="Special Issue: AI in Auditing"))
        storage.upsert(_make_record(
            title="CFP: Earnings Management",
            original_url="https://x.com/em",
        ))
        results = storage.search(query="AI in Auditing")
        assert len(results) == 1
        assert "AI" in results[0].title

    def test_search_by_keyword_in_abstract(self, storage):
        storage.upsert(_make_record(
            title="Unrelated Title",
            abstract_or_summary="This paper explores blockchain and XBRL integration.",
        ))
        results = storage.search(query="blockchain")
        assert len(results) == 1

    def test_search_by_venue(self, storage):
        storage.upsert(_make_record(title="JAR CFP", venue_abbreviation="JAR"))
        storage.upsert(_make_record(
            title="AJPT CFP",
            original_url="https://x.com/ajpt",
            venue_abbreviation="AJPT",
        ))
        results = storage.search(venue="AJPT")
        assert len(results) == 1
        assert results[0].venue_abbreviation == "AJPT"

    def test_search_by_type(self, storage):
        storage.upsert(_make_record(
            title="SI CFP",
            announcement_type="Special Issue",
        ))
        storage.upsert(_make_record(
            title="CC CFP",
            original_url="https://x.com/cc",
            announcement_type="Conference Call",
        ))
        results = storage.search(announcement_type="Special Issue")
        assert all(r.announcement_type == "Special Issue" for r in results)

    def test_search_excludes_expired_by_default(self, storage):
        storage.upsert(_make_record(title="Active", status="open"))
        storage.upsert(_make_record(
            title="Active Expired Match",
            original_url="https://x.com/exp",
            status="expired",
        ))
        results = storage.search(query="Active")
        statuses = {r.status for r in results}
        assert "expired" not in statuses

    def test_search_includes_expired_when_requested(self, storage):
        storage.upsert(_make_record(title="Active", status="open"))
        storage.upsert(_make_record(
            title="Active Expired",
            original_url="https://x.com/exp",
            status="expired",
        ))
        results = storage.search(query="Active", include_expired=True)
        assert len(results) == 2

    def test_search_empty_query_returns_all_active(self, storage):
        for i in range(3):
            storage.upsert(_make_record(title=f"CFP {i}", original_url=f"https://x.com/{i}"))
        results = storage.search()
        assert len(results) == 3

    def test_search_combined_filters(self, storage):
        storage.upsert(_make_record(
            title="JAR Special Issue: AI",
            venue_abbreviation="JAR",
            announcement_type="Special Issue",
            status="open",
        ))
        storage.upsert(_make_record(
            title="AJPT CFP: Auditing",
            original_url="https://x.com/ajpt",
            venue_abbreviation="AJPT",
            announcement_type="Call for Papers",
            status="open",
        ))
        results = storage.search(venue="JAR", announcement_type="Special Issue")
        assert len(results) == 1
        assert results[0].venue_abbreviation == "JAR"


# ── expire_past_deadlines ─────────────────────────────────────────────────────

class TestExpire:
    def test_marks_past_deadline_as_expired(self, storage):
        storage.upsert(_make_record(
            title="Past Deadline",
            submission_deadline="2020-01-01",
            status="open",
        ))
        count = storage.expire_past_deadlines()
        assert count == 1
        records = storage.get_by_status("expired")
        assert any(r.title == "Past Deadline" for r in records)

    def test_does_not_expire_future_deadline(self, storage):
        storage.upsert(_make_record(
            title="Future",
            submission_deadline="2099-12-31",
            status="open",
        ))
        count = storage.expire_past_deadlines()
        assert count == 0

    def test_does_not_expire_already_expired(self, storage):
        storage.upsert(_make_record(
            title="Already Expired",
            submission_deadline="2020-01-01",
            status="expired",
        ))
        count = storage.expire_past_deadlines()
        assert count == 0


# ── stats ─────────────────────────────────────────────────────────────────────

class TestStats:
    def test_stats_structure(self, storage):
        stats = storage.stats()
        assert "total" in stats
        assert "by_status" in stats
        assert "by_type" in stats

    def test_stats_counts_correctly(self, storage):
        storage.upsert(_make_record(title="A", status="open"))
        storage.upsert(_make_record(title="B", original_url="https://x.com/b", status="upcoming"))
        stats = storage.stats()
        assert stats["total"] == 2
        assert stats["by_status"].get("open", 0) >= 1
        assert stats["by_status"].get("upcoming", 0) >= 1


# ── get_recently_updated ──────────────────────────────────────────────────────

class TestRecentlyUpdated:
    def test_returns_limited_records(self, storage):
        for i in range(5):
            storage.upsert(_make_record(title=f"CFP {i}", original_url=f"https://x.com/{i}"))
        recent = storage.get_recently_updated(limit=3)
        assert len(recent) <= 3

    def test_ordered_by_updated_at_desc(self, storage):
        for i in range(3):
            storage.upsert(_make_record(title=f"CFP {i}", original_url=f"https://x.com/{i}"))
        recent = storage.get_recently_updated(limit=10)
        timestamps = [r.updated_at for r in recent]
        assert timestamps == sorted(timestamps, reverse=True)
