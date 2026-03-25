"""
run_state.py — Tracks per-source last-scraped timestamps for incremental scraping.

Persists a JSON file at config.LAST_RUN_FILE:
  {
    "sources": {
      "https://www.ssrn.com/index.cfm/en/arn/": "2025-03-20T07:15:00Z",
      ...
    },
    "last_full_run": "2025-03-20T07:15:00Z"
  }

Usage:
  state = RunState()
  if state.should_fetch(url, max_age_hours=168):   # 1 week
      html = fetch(url)
      state.mark_fetched(url)
  state.save()
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from . import config

logger = logging.getLogger(__name__)


def _now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _parse_iso(ts: str) -> Optional[datetime]:
    if not ts:
        return None
    try:
        # Handle both offset-aware and naive
        if ts.endswith("Z"):
            ts = ts[:-1] + "+00:00"
        return datetime.fromisoformat(ts)
    except ValueError:
        return None


class RunState:
    """Lightweight JSON-backed state file for incremental scraping."""

    def __init__(self, path=None):
        self._path = path or config.LAST_RUN_FILE
        self._data: dict = {"sources": {}, "last_full_run": None}
        self._load()

    def _load(self):
        try:
            if self._path.exists():
                with open(self._path, encoding="utf-8") as fh:
                    self._data = json.load(fh)
        except (json.JSONDecodeError, OSError) as exc:
            logger.warning("Could not load run state: %s — starting fresh.", exc)
            self._data = {"sources": {}, "last_full_run": None}

    def save(self):
        try:
            with open(self._path, "w", encoding="utf-8") as fh:
                json.dump(self._data, fh, indent=2)
        except OSError as exc:
            logger.error("Could not save run state: %s", exc)

    def last_fetched(self, url: str) -> Optional[datetime]:
        ts = self._data["sources"].get(url)
        return _parse_iso(ts) if ts else None

    def mark_fetched(self, url: str):
        self._data["sources"][url] = _now_utc()

    def mark_full_run(self):
        self._data["last_full_run"] = _now_utc()

    def last_full_run(self) -> Optional[datetime]:
        return _parse_iso(self._data.get("last_full_run") or "")

    def should_fetch(self, url: str, max_age_hours: float = 168.0) -> bool:
        """
        Returns True if the URL has never been fetched, or was last fetched
        more than `max_age_hours` ago (default: 168h = 1 week).
        Pass max_age_hours=0 to always fetch (force mode).
        """
        if max_age_hours == 0:
            return True
        last = self.last_fetched(url)
        if last is None:
            return True
        age = datetime.now(timezone.utc) - last
        return age > timedelta(hours=max_age_hours)

    def hours_since_last_run(self) -> Optional[float]:
        last = self.last_full_run()
        if last is None:
            return None
        delta = datetime.now(timezone.utc) - last
        return delta.total_seconds() / 3600

    def summary(self) -> dict:
        hours = self.hours_since_last_run()
        return {
            "last_full_run": self._data.get("last_full_run"),
            "hours_since_last_run": round(hours, 1) if hours is not None else None,
            "tracked_sources": len(self._data["sources"]),
        }
