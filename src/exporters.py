"""
exporters.py — CSV, JSON, and Markdown export for CFP Monitor.

Three exporters:
  CSVExporter    — flat CSV with all normalised fields
  JSONExporter   — pretty-printed JSON list
  MarkdownExporter — human-readable weekly summary grouped by type/status
"""

from __future__ import annotations

import csv
import json
import logging
from datetime import date, datetime
from pathlib import Path
from typing import List, Optional

from . import config
from .models import CFPRecord

logger = logging.getLogger(__name__)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _flat_record(rec: CFPRecord) -> dict:
    """Produce a flat dict suitable for CSV (all values are strings)."""
    d = rec.to_dict()
    # Deserialise JSON lists back to pipe-separated strings for CSV readability
    for f in ("topic_keywords", "guest_editors", "editors"):
        val = d.get(f)
        if isinstance(val, str):
            try:
                lst = json.loads(val)
                d[f] = " | ".join(str(x) for x in lst)
            except (json.JSONDecodeError, TypeError):
                pass
    return d


CSV_COLUMNS = [
    "id", "source_type", "venue_full_name", "venue_abbreviation",
    "announcement_type", "title", "subtitle",
    "submission_deadline", "submission_deadline_raw",
    "event_date_or_publication_timeline",
    "status", "topic_keywords", "abstract_or_summary",
    "guest_editors", "editors", "conference_track_or_section",
    "publisher_or_association", "original_url", "pdf_url",
    "source_page", "date_posted", "date_scraped",
    "notes", "created_at", "updated_at",
]


# ── CSV ───────────────────────────────────────────────────────────────────────

class CSVExporter:
    def export(self, records: List[CFPRecord], path: Optional[Path] = None) -> Path:
        path = path or config.CSV_EXPORT_FILE
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        with open(path, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(
                fh, fieldnames=CSV_COLUMNS, extrasaction="ignore"
            )
            writer.writeheader()
            for rec in records:
                writer.writerow(_flat_record(rec))

        logger.info("CSV exported: %s (%d records)", path, len(records))
        return path


# ── JSON ──────────────────────────────────────────────────────────────────────

class JSONExporter:
    def export(self, records: List[CFPRecord], path: Optional[Path] = None) -> Path:
        path = path or config.JSON_EXPORT_FILE
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        data = []
        for rec in records:
            d = rec.to_dict()
            # Deserialise JSON list fields back to actual lists for JSON output
            for f in ("topic_keywords", "guest_editors", "editors"):
                val = d.get(f)
                if isinstance(val, str):
                    try:
                        d[f] = json.loads(val)
                    except (json.JSONDecodeError, TypeError):
                        d[f] = []
            data.append(d)

        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, default=str)

        logger.info("JSON exported: %s (%d records)", path, len(records))
        return path


# ── Markdown summary ──────────────────────────────────────────────────────────

class MarkdownExporter:
    """
    Generates a human-readable weekly summary grouped into:
      - New CFPs
      - New Special Issues
      - New Conference Calls
      - Updated Announcements
      - Expired Items
    """

    def export(
        self,
        new_records: List[CFPRecord],
        updated_records: List[CFPRecord],
        all_active: List[CFPRecord],
        path: Optional[Path] = None,
    ) -> Path:
        path = path or config.SUMMARY_MD_FILE
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        lines = self._build(new_records, updated_records, all_active)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines))

        logger.info("Markdown summary exported: %s", path)
        return path

    def _build(
        self,
        new_records: List[CFPRecord],
        updated_records: List[CFPRecord],
        all_active: List[CFPRecord],
    ) -> list[str]:
        today = datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")
        lines = [
            f"# CFP Monitor — Weekly Summary",
            f"",
            f"_Generated: {today}_",
            f"",
            f"---",
            f"",
        ]

        # Overview table
        lines += self._overview_table(all_active)
        lines += ["", "---", ""]

        # New CFPs
        new_cfps = [r for r in new_records if r.announcement_type == "Call for Papers"]
        lines += self._section("New Calls for Papers", new_cfps)

        # New Special Issues
        new_si = [r for r in new_records if r.announcement_type == "Special Issue"]
        lines += self._section("New Special Issues", new_si)

        # New Conference Calls
        new_conf = [r for r in new_records if r.announcement_type == "Conference Call"]
        lines += self._section("New Conference Calls", new_conf)

        # Updated
        lines += self._section("Updated Announcements", updated_records, badge="UPDATED")

        # Expired (from all records)
        expired = [r for r in all_active if r.status == "expired"]
        lines += self._section("Expired Items", expired, badge="EXPIRED")

        return lines

    def _overview_table(self, records: List[CFPRecord]) -> list[str]:
        open_n = sum(1 for r in records if r.status == "open")
        upcoming_n = sum(1 for r in records if r.status == "upcoming")
        expired_n = sum(1 for r in records if r.status == "expired")
        unclear_n = sum(1 for r in records if r.status == "unclear")
        return [
            "## Overview",
            "",
            "| Status | Count |",
            "|--------|------:|",
            f"| Open | {open_n} |",
            f"| Upcoming | {upcoming_n} |",
            f"| Expired | {expired_n} |",
            f"| Unclear | {unclear_n} |",
            f"| **Total** | **{len(records)}** |",
            "",
        ]

    def _section(
        self,
        heading: str,
        records: List[CFPRecord],
        badge: Optional[str] = None,
    ) -> list[str]:
        lines = [f"## {heading}", ""]
        if not records:
            lines += ["_None found._", ""]
            return lines

        for rec in sorted(records, key=lambda r: r.submission_deadline or "9999"):
            lines += self._record_block(rec, badge)
            lines.append("")
        return lines

    def _record_block(self, rec: CFPRecord, badge: Optional[str] = None) -> list[str]:
        venue = rec.venue_abbreviation or rec.venue_full_name or "Unknown venue"
        title = rec.title or "(no title)"
        deadline = rec.submission_deadline or rec.submission_deadline_raw or "_unknown_"
        status_tag = f"`{rec.status.upper()}`" if rec.status else ""
        badge_tag = f" **[{badge}]**" if badge else ""

        lines = [
            f"### {venue} — {title[:100]}{badge_tag}",
            "",
            f"- **Type:** {rec.announcement_type or 'Unknown'}",
            f"- **Status:** {status_tag}",
            f"- **Submission deadline:** {deadline}",
        ]
        if rec.event_date_or_publication_timeline:
            lines.append(f"- **Event/publication date:** {rec.event_date_or_publication_timeline}")
        if rec.guest_editors:
            lines.append(f"- **Guest editors:** {', '.join(rec.guest_editors)}")
        if rec.topic_keywords:
            lines.append(f"- **Keywords:** {', '.join(rec.topic_keywords[:8])}")
        if rec.abstract_or_summary:
            summary = rec.abstract_or_summary[:350].replace("\n", " ")
            lines.append(f"- **Summary:** {summary}...")
        if rec.original_url:
            lines.append(f"- **URL:** {rec.original_url}")
        if rec.pdf_url:
            lines.append(f"- **PDF:** {rec.pdf_url}")
        return lines
