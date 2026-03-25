"""
tests/test_profiles.py — Tests for the named topic profile persistence (profiles.py).
"""

import json
import tempfile
from pathlib import Path

import pytest

from src.profiles import ProfileStore, _safe_name


# ── _safe_name ────────────────────────────────────────────────────────────────

class TestSafeName:
    def test_alphanumeric_unchanged(self):
        assert _safe_name("ai_auditing") == "ai_auditing"

    def test_spaces_replaced(self):
        assert _safe_name("AI Auditing") == "ai_auditing"

    def test_special_chars_replaced(self):
        result = _safe_name("AI & Auditing! (2025)")
        assert " " not in result
        assert "!" not in result
        assert "(" not in result

    def test_long_name_truncated(self):
        long = "a" * 100
        assert len(_safe_name(long)) <= 64

    def test_strips_whitespace(self):
        assert _safe_name("  name  ") == "name"

    def test_lowercase(self):
        assert _safe_name("MyProfile") == "myprofile"


# ── ProfileStore ─────────────────────────────────────────────────────────────

@pytest.fixture()
def store(tmp_path):
    """ProfileStore backed by a temporary directory."""
    return ProfileStore(directory=tmp_path / "profiles")


class TestProfileStoreSaveLoad:
    def test_save_creates_file(self, store, tmp_path):
        store.save("test_profile", "AI in auditing, LLM assurance")
        assert (store._dir / "test_profile.json").exists()

    def test_load_returns_topic(self, store):
        store.save("my_topic", "earnings management, accruals")
        result = store.load("my_topic")
        assert result == "earnings management, accruals"

    def test_load_nonexistent_returns_none(self, store):
        result = store.load("does_not_exist")
        assert result is None

    def test_save_overwrites_existing(self, store):
        store.save("dup", "first topic")
        store.save("dup", "second topic")
        assert store.load("dup") == "second topic"

    def test_save_returns_path(self, store):
        p = store.save("check_path", "some topic")
        assert isinstance(p, Path)
        assert p.exists()

    def test_json_format(self, store):
        store.save("fmt_test", "test topic text")
        path = store._dir / "fmt_test.json"
        with open(path) as f:
            data = json.load(f)
        assert data["name"] == "fmt_test"
        assert data["topic"] == "test topic text"
        assert "saved_at" in data

    def test_name_with_spaces_normalised(self, store):
        store.save("my topic profile", "some text")
        # Should save with underscores
        assert (store._dir / "my_topic_profile.json").exists()

    def test_load_name_with_spaces(self, store):
        store.save("spaced name", "hello world")
        result = store.load("spaced name")
        assert result == "hello world"


class TestProfileStoreDelete:
    def test_delete_existing(self, store):
        store.save("to_delete", "text")
        assert store.delete("to_delete") is True
        assert store.load("to_delete") is None

    def test_delete_nonexistent_returns_false(self, store):
        assert store.delete("ghost") is False


class TestProfileStoreList:
    def test_empty_list(self, store):
        assert store.list_profiles() == []

    def test_list_shows_saved_profiles(self, store):
        store.save("profile_a", "topic A text")
        store.save("profile_b", "topic B text")
        profiles = store.list_profiles()
        names = [p["name"] for p in profiles]
        assert "profile_a" in names
        assert "profile_b" in names

    def test_list_includes_preview(self, store):
        store.save("preview_test", "this is a long topic description for preview")
        profiles = store.list_profiles()
        p = next(x for x in profiles if x["name"] == "preview_test")
        assert "this is a long topic" in p["topic_preview"]

    def test_list_includes_saved_at(self, store):
        store.save("ts_test", "ts topic")
        profiles = store.list_profiles()
        p = next(x for x in profiles if x["name"] == "ts_test")
        assert p["saved_at"]

    def test_corrupted_file_skipped(self, store):
        store.save("good", "good topic")
        # Write a corrupted JSON file
        bad_path = store._dir / "bad.json"
        bad_path.write_text("NOT_JSON{{{")
        # Should not raise; corrupted entry is skipped
        profiles = store.list_profiles()
        names = [p["name"] for p in profiles]
        assert "good" in names
        assert not any("bad" in n for n in names)


class TestProfileStoreExists:
    def test_exists_after_save(self, store):
        store.save("existing", "text")
        assert store.exists("existing") is True

    def test_not_exists_before_save(self, store):
        assert store.exists("missing") is False

    def test_not_exists_after_delete(self, store):
        store.save("temp", "text")
        store.delete("temp")
        assert store.exists("temp") is False
