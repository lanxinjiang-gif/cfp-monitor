"""
profiles.py — Named topic profile persistence for CFP Monitor.

Saves and loads topic profiles as JSON in data/profiles/.
Each profile stores the raw topic text and is identified by a short name.

Usage:
  from .profiles import ProfileStore
  store = ProfileStore()
  store.save("ai_auditing", "AI in auditing, LLM assurance, audit quality")
  topic = store.load("ai_auditing")
  print(store.list_profiles())
"""

from __future__ import annotations

import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from . import config

logger = logging.getLogger(__name__)

_PROFILES_DIR = config.DATA_DIR / "profiles"


def _safe_name(name: str) -> str:
    """Sanitise a profile name to a safe filename."""
    return re.sub(r"[^\w\-]", "_", name.strip().lower())[:64]


class ProfileStore:
    """Persist named research-topic profiles as JSON files."""

    def __init__(self, directory: Optional[Path] = None):
        self._dir = directory or _PROFILES_DIR
        self._dir.mkdir(parents=True, exist_ok=True)

    def _path(self, name: str) -> Path:
        return self._dir / f"{_safe_name(name)}.json"

    def save(self, name: str, topic: str) -> Path:
        """Save or overwrite a named topic profile."""
        data = {
            "name": name,
            "topic": topic,
            "saved_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        path = self._path(name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        logger.info("Saved topic profile '%s' → %s", name, path)
        return path

    def load(self, name: str) -> Optional[str]:
        """Return the topic text for a saved profile, or None if not found."""
        path = self._path(name)
        if not path.exists():
            logger.error("Profile not found: '%s' (looked in %s)", name, path)
            return None
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data.get("topic", "")

    def delete(self, name: str) -> bool:
        path = self._path(name)
        if path.exists():
            path.unlink()
            logger.info("Deleted profile '%s'.", name)
            return True
        return False

    def list_profiles(self) -> list[dict]:
        """Return a list of all saved profiles as dicts (name, topic_preview, saved_at)."""
        profiles = []
        for p in sorted(self._dir.glob("*.json")):
            try:
                with open(p, encoding="utf-8") as fh:
                    data = json.load(fh)
                profiles.append(
                    {
                        "name": data.get("name", p.stem),
                        "topic_preview": (data.get("topic", "")[:80] + "..."),
                        "saved_at": data.get("saved_at", ""),
                        "file": str(p),
                    }
                )
            except (json.JSONDecodeError, OSError):
                continue
        return profiles

    def exists(self, name: str) -> bool:
        return self._path(name).exists()
