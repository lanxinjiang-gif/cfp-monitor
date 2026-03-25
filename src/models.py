"""
models.py — Canonical data models for CFP Monitor.

Uses Python dataclasses throughout. No external dependencies required.
JSON serialisation helpers are included for storage and export.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass, field, asdict
from datetime import date, datetime
from typing import List, Optional


# ── Core record ───────────────────────────────────────────────────────────────

@dataclass
class CFPRecord:
    """Normalised representation of a single CFP / special-issue / conference-call."""

    # Identifiers
    id: str = field(default_factory=lambda: str(uuid.uuid4()))

    # Venue classification
    source_type: Optional[str] = None          # "journal" | "conference"
    venue_full_name: Optional[str] = None
    venue_abbreviation: Optional[str] = None

    # Announcement metadata
    announcement_type: Optional[str] = None    # "Call for Papers" | "Special Issue" | "Conference Call" | "Other"
    title: str = ""
    subtitle: Optional[str] = None
    topic_keywords: List[str] = field(default_factory=list)
    abstract_or_summary: Optional[str] = None

    # Dates
    submission_deadline: Optional[str] = None        # ISO-8601 date string or None
    submission_deadline_raw: Optional[str] = None    # original text before parsing
    event_date_or_publication_timeline: Optional[str] = None

    # People
    guest_editors: List[str] = field(default_factory=list)
    editors: List[str] = field(default_factory=list)

    # Structure
    conference_track_or_section: Optional[str] = None
    publisher_or_association: Optional[str] = None

    # Provenance
    source_page: Optional[str] = None       # page where the link was found
    original_url: Optional[str] = None      # canonical link to the announcement
    pdf_url: Optional[str] = None

    # Timestamps
    date_posted: Optional[str] = None       # as reported by source
    date_scraped: str = field(
        default_factory=lambda: datetime.utcnow().isoformat(timespec="seconds") + "Z"
    )

    # Status
    status: str = "unclear"                 # "open" | "upcoming" | "expired" | "unclear"
    notes: Optional[str] = None

    # Internal tracking
    created_at: str = field(
        default_factory=lambda: datetime.utcnow().isoformat(timespec="seconds") + "Z"
    )
    updated_at: str = field(
        default_factory=lambda: datetime.utcnow().isoformat(timespec="seconds") + "Z"
    )

    # ── Helpers ────────────────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        d = asdict(self)
        # Serialise lists to JSON strings for flat storage
        d["topic_keywords"] = json.dumps(d["topic_keywords"])
        d["guest_editors"] = json.dumps(d["guest_editors"])
        d["editors"] = json.dumps(d["editors"])
        return d

    @classmethod
    def from_dict(cls, d: dict) -> "CFPRecord":
        d = dict(d)
        for list_field in ("topic_keywords", "guest_editors", "editors"):
            raw = d.get(list_field)
            if isinstance(raw, str):
                try:
                    d[list_field] = json.loads(raw)
                except (json.JSONDecodeError, TypeError):
                    d[list_field] = []
            elif raw is None:
                d[list_field] = []
        return cls(**{k: v for k, v in d.items() if k in cls.__dataclass_fields__})

    def is_expired(self) -> bool:
        if self.submission_deadline:
            try:
                dl = date.fromisoformat(self.submission_deadline)
                return dl < date.today()
            except ValueError:
                pass
        return self.status == "expired"

    def fingerprint(self) -> str:
        """Deterministic identifier for deduplication (venue + title sketch)."""
        parts = [
            (self.venue_abbreviation or "").lower().strip(),
            _normalise_title(self.title),
        ]
        return " || ".join(parts)


# ── Change log ────────────────────────────────────────────────────────────────

@dataclass
class ChangeLogEntry:
    """Records a single field change on an existing CFPRecord."""

    id: Optional[int] = None            # auto-assigned by SQLite
    record_id: str = ""
    changed_at: str = field(
        default_factory=lambda: datetime.utcnow().isoformat(timespec="seconds") + "Z"
    )
    field_name: str = ""
    old_value: Optional[str] = None
    new_value: Optional[str] = None

    def to_dict(self) -> dict:
        return asdict(self)


# ── Recommendation output ─────────────────────────────────────────────────────

@dataclass
class RecommendationResult:
    """Result of matching a user topic against a CFPRecord."""

    rank: int = 0
    record: Optional[CFPRecord] = None
    fit_score: float = 0.0              # 0–100
    fit_label: str = "weak fit"         # "direct fit" | "plausible fit" | "weak fit"
    why_it_matches: str = ""
    possible_concerns_or_mismatches: str = ""
    score_breakdown: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        d = asdict(self)
        if self.record:
            d["record"] = self.record.to_dict()
        return d

    @property
    def venue(self) -> str:
        return self.record.venue_abbreviation or self.record.venue_full_name or "Unknown" if self.record else "Unknown"

    @property
    def deadline(self) -> str:
        return (self.record.submission_deadline or self.record.submission_deadline_raw or "Unknown") if self.record else "Unknown"

    @property
    def source_url(self) -> str:
        return self.record.original_url or self.record.source_page or "" if self.record else ""


# ── User topic profile ────────────────────────────────────────────────────────

@dataclass
class TopicProfile:
    """Parsed representation of a user's research topic for matching."""

    raw_text: str = ""
    keywords: List[str] = field(default_factory=list)
    method_terms: List[str] = field(default_factory=list)
    domain_terms: List[str] = field(default_factory=list)
    all_tokens: List[str] = field(default_factory=list)


# ── Internal utility ──────────────────────────────────────────────────────────

def _normalise_title(title: str) -> str:
    """Lower-case, collapse whitespace, strip punctuation for fingerprinting."""
    import re
    t = title.lower()
    t = re.sub(r"[^\w\s]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t
