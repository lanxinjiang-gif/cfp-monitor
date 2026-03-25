"""
storage.py — SQLite persistence layer for CFP Monitor.

Schema:
  cfp_records   — canonical record table
  change_log    — field-level change history

All JSON list fields (topic_keywords, guest_editors, editors) are stored
as JSON strings and decoded on read.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Iterator, List, Optional

from . import config
from .models import CFPRecord, ChangeLogEntry

logger = logging.getLogger(__name__)

# ── DDL ───────────────────────────────────────────────────────────────────────

_CREATE_CFP_TABLE = """
CREATE TABLE IF NOT EXISTS cfp_records (
    id                                TEXT PRIMARY KEY,
    source_type                       TEXT,
    venue_full_name                   TEXT,
    venue_abbreviation                TEXT,
    announcement_type                 TEXT,
    title                             TEXT NOT NULL,
    subtitle                          TEXT,
    topic_keywords                    TEXT,  -- JSON array
    abstract_or_summary               TEXT,
    submission_deadline               TEXT,
    submission_deadline_raw           TEXT,
    event_date_or_publication_timeline TEXT,
    guest_editors                     TEXT,  -- JSON array
    editors                           TEXT,  -- JSON array
    conference_track_or_section       TEXT,
    publisher_or_association          TEXT,
    source_page                       TEXT,
    original_url                      TEXT,
    pdf_url                           TEXT,
    date_posted                       TEXT,
    date_scraped                      TEXT,
    status                            TEXT,
    notes                             TEXT,
    created_at                        TEXT,
    updated_at                        TEXT
);
"""

_CREATE_CHANGELOG_TABLE = """
CREATE TABLE IF NOT EXISTS change_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    record_id   TEXT NOT NULL,
    changed_at  TEXT NOT NULL,
    field_name  TEXT NOT NULL,
    old_value   TEXT,
    new_value   TEXT,
    FOREIGN KEY (record_id) REFERENCES cfp_records(id)
);
"""

_CREATE_FINGERPRINT_INDEX = """
CREATE INDEX IF NOT EXISTS idx_venue_title
    ON cfp_records (venue_abbreviation, title);
"""

_MUTABLE_FIELDS = {
    "submission_deadline",
    "submission_deadline_raw",
    "status",
    "title",
    "subtitle",
    "abstract_or_summary",
    "event_date_or_publication_timeline",
    "guest_editors",
    "editors",
    "topic_keywords",
    "pdf_url",
    "notes",
    "updated_at",
    "date_scraped",
}


# ── Connection manager ────────────────────────────────────────────────────────

@contextmanager
def _connect(db_path=None) -> Iterator[sqlite3.Connection]:
    path = db_path or config.DB_PATH
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


# ── Storage class ─────────────────────────────────────────────────────────────

class CFPStorage:
    """High-level interface to the SQLite database."""

    def __init__(self, db_path=None):
        self.db_path = db_path or config.DB_PATH
        self._initialise()

    def _initialise(self):
        with _connect(self.db_path) as conn:
            conn.executescript(
                _CREATE_CFP_TABLE
                + _CREATE_CHANGELOG_TABLE
                + _CREATE_FINGERPRINT_INDEX
            )
        logger.debug("Database initialised at %s", self.db_path)

    # ── Write ─────────────────────────────────────────────────────────────────

    def upsert(self, record: CFPRecord) -> tuple[str, bool]:
        """
        Insert a new record or update an existing one matched by fingerprint.

        Returns (record_id, is_new).
        Logs field-level changes to change_log for existing records.
        """
        existing = self._find_by_fingerprint(record.fingerprint())

        if existing is None:
            self._insert(record)
            logger.info("NEW record: [%s] %s", record.venue_abbreviation, record.title[:60])
            return record.id, True

        # Merge: update mutable fields that have changed
        changes = self._compute_changes(existing, record)
        if changes:
            record.id = existing.id
            record.created_at = existing.created_at
            record.updated_at = datetime.utcnow().isoformat(timespec="seconds") + "Z"
            self._update(record)
            self._log_changes(existing.id, changes)
            logger.info(
                "UPDATED record [%s]: %d field(s) changed",
                existing.id[:8],
                len(changes),
            )
        return existing.id, False

    def _insert(self, record: CFPRecord):
        d = record.to_dict()
        cols = list(d.keys())
        placeholders = ",".join("?" * len(cols))
        sql = f"INSERT INTO cfp_records ({','.join(cols)}) VALUES ({placeholders})"
        with _connect(self.db_path) as conn:
            conn.execute(sql, list(d.values()))

    def _update(self, record: CFPRecord):
        d = record.to_dict()
        set_clause = ", ".join(f"{k} = ?" for k in d if k != "id")
        values = [v for k, v in d.items() if k != "id"] + [record.id]
        sql = f"UPDATE cfp_records SET {set_clause} WHERE id = ?"
        with _connect(self.db_path) as conn:
            conn.execute(sql, values)

    def _log_changes(self, record_id: str, changes: list[tuple[str, str, str]]):
        now = datetime.utcnow().isoformat(timespec="seconds") + "Z"
        rows = [(record_id, now, field, old, new) for field, old, new in changes]
        with _connect(self.db_path) as conn:
            conn.executemany(
                "INSERT INTO change_log (record_id, changed_at, field_name, old_value, new_value) "
                "VALUES (?,?,?,?,?)",
                rows,
            )

    # ── Read ──────────────────────────────────────────────────────────────────

    def _find_by_fingerprint(self, fingerprint: str) -> Optional[CFPRecord]:
        """
        Fingerprint = venue_abbr || normalised_title.
        We do a DB-level approximate match on venue + truncated title.
        """
        parts = fingerprint.split(" || ")
        if len(parts) < 2:
            return None
        venue_part, title_part = parts[0], parts[1]

        # Normalize punctuation in the stored title to match the fingerprint pattern.
        # _normalise_title strips all non-word chars; we approximate this in SQL
        # by removing the most common punctuation via chained REPLACE calls.
        sql = """
            SELECT * FROM cfp_records
            WHERE LOWER(TRIM(COALESCE(venue_abbreviation,''))) = ?
              AND LOWER(REPLACE(REPLACE(REPLACE(REPLACE(REPLACE(
                    title, ',', ''), '.', ''), ':', ''), ';', ''), '?', '')) LIKE ?
            ORDER BY created_at DESC
            LIMIT 1
        """
        with _connect(self.db_path) as conn:
            row = conn.execute(
                sql, (venue_part, f"%{title_part[:60]}%")
            ).fetchone()
        return CFPRecord.from_dict(dict(row)) if row else None

    def get_all(self, include_expired: bool = True) -> List[CFPRecord]:
        sql = "SELECT * FROM cfp_records"
        params: list = []
        if not include_expired:
            sql += " WHERE status != 'expired'"
        sql += " ORDER BY submission_deadline ASC, created_at DESC"
        with _connect(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [CFPRecord.from_dict(dict(r)) for r in rows]

    def get_by_status(self, status: str) -> List[CFPRecord]:
        with _connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM cfp_records WHERE status = ? ORDER BY submission_deadline ASC",
                (status,),
            ).fetchall()
        return [CFPRecord.from_dict(dict(r)) for r in rows]

    def get_by_venue(self, venue_abbr: str) -> List[CFPRecord]:
        with _connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM cfp_records WHERE venue_abbreviation = ?",
                (venue_abbr,),
            ).fetchall()
        return [CFPRecord.from_dict(dict(r)) for r in rows]

    def get_recently_updated(self, limit: int = 20) -> List[CFPRecord]:
        with _connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM cfp_records ORDER BY updated_at DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [CFPRecord.from_dict(dict(r)) for r in rows]

    def get_change_log(self, record_id: str) -> List[ChangeLogEntry]:
        with _connect(self.db_path) as conn:
            rows = conn.execute(
                "SELECT * FROM change_log WHERE record_id = ? ORDER BY changed_at ASC",
                (record_id,),
            ).fetchall()
        return [ChangeLogEntry(**dict(r)) for r in rows]

    def expire_past_deadlines(self) -> int:
        """Mark all records whose ISO deadline has passed as 'expired'. Returns count."""
        today = datetime.utcnow().date().isoformat()
        with _connect(self.db_path) as conn:
            cur = conn.execute(
                """
                UPDATE cfp_records
                   SET status = 'expired',
                       updated_at = ?
                 WHERE submission_deadline IS NOT NULL
                   AND submission_deadline < ?
                   AND status != 'expired'
                """,
                (datetime.utcnow().isoformat(timespec="seconds") + "Z", today),
            )
        count = cur.rowcount
        if count:
            logger.info("Marked %d record(s) as expired.", count)
        return count

    def search(
        self,
        query: str = "",
        venue: Optional[str] = None,
        announcement_type: Optional[str] = None,
        status: Optional[str] = None,
        include_expired: bool = False,
    ) -> List[CFPRecord]:
        """
        Full-text keyword search across title, abstract, keywords, and venue fields.

        Supports optional filters:
          venue             — match venue_abbreviation or venue_full_name (case-insensitive)
          announcement_type — exact match on announcement_type
          status            — exact match on status
          include_expired   — if False (default), exclude expired records
        """
        clauses: list[str] = []
        params: list = []

        if not include_expired:
            clauses.append("status != 'expired'")

        if status:
            clauses.append("LOWER(status) = LOWER(?)")
            params.append(status)

        if venue:
            clauses.append(
                "(LOWER(venue_abbreviation) = LOWER(?) OR LOWER(venue_full_name) LIKE LOWER(?))"
            )
            params.extend([venue, f"%{venue}%"])

        if announcement_type:
            clauses.append("LOWER(announcement_type) LIKE LOWER(?)")
            params.append(f"%{announcement_type}%")

        if query:
            term = f"%{query.lower()}%"
            clauses.append(
                "(LOWER(title) LIKE ? OR LOWER(COALESCE(abstract_or_summary,'')) LIKE ? "
                "OR LOWER(COALESCE(topic_keywords,'')) LIKE ? "
                "OR LOWER(COALESCE(venue_full_name,'')) LIKE ?)"
            )
            params.extend([term, term, term, term])

        sql = "SELECT * FROM cfp_records"
        if clauses:
            sql += " WHERE " + " AND ".join(clauses)
        sql += " ORDER BY submission_deadline ASC, created_at DESC"

        with _connect(self.db_path) as conn:
            rows = conn.execute(sql, params).fetchall()
        return [CFPRecord.from_dict(dict(r)) for r in rows]

    def stats(self) -> dict:
        with _connect(self.db_path) as conn:
            total = conn.execute("SELECT COUNT(*) FROM cfp_records").fetchone()[0]
            by_status = conn.execute(
                "SELECT status, COUNT(*) FROM cfp_records GROUP BY status"
            ).fetchall()
            by_type = conn.execute(
                "SELECT announcement_type, COUNT(*) FROM cfp_records GROUP BY announcement_type"
            ).fetchall()
        return {
            "total": total,
            "by_status": {r[0]: r[1] for r in by_status},
            "by_type": {r[0]: r[1] for r in by_type},
        }

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _compute_changes(
        old: CFPRecord, new: CFPRecord
    ) -> list[tuple[str, str, str]]:
        """Return list of (field, old_value, new_value) for meaningful field changes."""
        changes = []
        old_d = old.to_dict()
        new_d = new.to_dict()
        for field in _MUTABLE_FIELDS - {"updated_at", "date_scraped"}:
            ov = str(old_d.get(field) or "")
            nv = str(new_d.get(field) or "")
            if ov != nv and nv:  # only log if new value is non-empty
                changes.append((field, ov, nv))
        return changes
