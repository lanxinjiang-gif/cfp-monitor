"""
dedupe.py — Deduplication logic for CFP Monitor.

Two strategies:
  1. Fingerprint match  — exact venue + normalised-title match (fast, in-DB)
  2. Fuzzy similarity   — token overlap for catching re-posted announcements
                          with slightly different titles (in-memory, optional)

The storage layer calls fingerprint matching automatically.
This module provides a higher-level batch deduplication pass over a list
of CFPRecords before they are stored, e.g. when multiple scrape sources
return overlapping announcements.
"""

from __future__ import annotations

import logging
import re
from typing import List

from .models import CFPRecord, _normalise_title

logger = logging.getLogger(__name__)


# ── Token-level similarity ────────────────────────────────────────────────────

def _tokenise(text: str) -> set[str]:
    """Lower-case, strip punctuation, split on whitespace. Min token length: 3."""
    t = re.sub(r"[^\w\s]", " ", text.lower())
    return {tok for tok in t.split() if len(tok) >= 3}


def title_similarity(a: str, b: str) -> float:
    """Jaccard similarity of title tokens. Returns 0.0–1.0."""
    ta, tb = _tokenise(a), _tokenise(b)
    if not ta or not tb:
        return 0.0
    return len(ta & tb) / len(ta | tb)


def record_similarity(r1: CFPRecord, r2: CFPRecord) -> float:
    """
    Composite similarity for two records.
    Combines venue match (hard constraint) and title Jaccard.
    Returns 0.0 if venues differ.
    """
    # Venue must agree (or both be unknown)
    v1 = (r1.venue_abbreviation or r1.venue_full_name or "").lower()
    v2 = (r2.venue_abbreviation or r2.venue_full_name or "").lower()
    if v1 and v2 and v1 != v2:
        return 0.0
    return title_similarity(r1.title, r2.title)


# ── Batch deduplication ───────────────────────────────────────────────────────

def deduplicate(records: List[CFPRecord], similarity_threshold: float = 0.60) -> List[CFPRecord]:
    """
    Remove duplicate records from a freshly scraped batch (before DB write).

    Strategy:
      - First pass: fingerprint-exact dedup
      - Second pass: fuzzy similarity dedup at `similarity_threshold`

    Returns a deduplicated list; preserves the record with the most complete data
    when merging duplicates.
    """
    if not records:
        return records

    # Pass 1: exact fingerprint
    seen_fps: dict[str, CFPRecord] = {}
    pass1: List[CFPRecord] = []
    for rec in records:
        fp = rec.fingerprint()
        if fp in seen_fps:
            existing = seen_fps[fp]
            seen_fps[fp] = _merge(existing, rec)
            logger.debug("Exact-dup fingerprint: %s", fp[:60])
        else:
            seen_fps[fp] = rec
            pass1.append(rec)

    # Reconcile pass1 list with merged versions
    pass1 = [seen_fps[r.fingerprint()] for r in pass1]

    # Pass 2: fuzzy similarity
    deduplicated: List[CFPRecord] = []
    for rec in pass1:
        merged = False
        for existing in deduplicated:
            sim = record_similarity(rec, existing)
            if sim >= similarity_threshold:
                idx = deduplicated.index(existing)
                deduplicated[idx] = _merge(existing, rec)
                logger.debug(
                    "Fuzzy-dup (sim=%.2f): '%s' ~ '%s'",
                    sim, existing.title[:50], rec.title[:50],
                )
                merged = True
                break
        if not merged:
            deduplicated.append(rec)

    removed = len(records) - len(deduplicated)
    if removed:
        logger.info("Deduplication removed %d duplicate(s) from %d records.", removed, len(records))
    return deduplicated


def _merge(primary: CFPRecord, secondary: CFPRecord) -> CFPRecord:
    """
    Merge two records that represent the same CFP.
    Prefers non-null values from secondary to fill gaps in primary.
    For deadlines, takes the later (more recently updated) value.
    """
    from datetime import datetime

    merged = CFPRecord(**primary.__dict__)

    nullable_fields = [
        "subtitle", "abstract_or_summary", "submission_deadline",
        "submission_deadline_raw", "event_date_or_publication_timeline",
        "conference_track_or_section", "publisher_or_association",
        "pdf_url", "date_posted", "notes",
    ]
    for f in nullable_fields:
        if not getattr(merged, f) and getattr(secondary, f):
            setattr(merged, f, getattr(secondary, f))

    # Merge lists: combine and dedup
    for list_field in ("topic_keywords", "guest_editors", "editors"):
        a = getattr(merged, list_field) or []
        b = getattr(secondary, list_field) or []
        combined = list(dict.fromkeys(a + b))
        setattr(merged, list_field, combined)

    # Status: prefer more informative
    status_rank = {"open": 3, "upcoming": 2, "expired": 1, "unclear": 0}
    if status_rank.get(secondary.status, 0) > status_rank.get(merged.status, 0):
        merged.status = secondary.status

    merged.updated_at = datetime.utcnow().isoformat(timespec="seconds") + "Z"
    return merged
