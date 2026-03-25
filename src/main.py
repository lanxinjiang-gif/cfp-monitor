"""
main.py — CLI entry point for CFP Monitor.

Commands:
  python -m src.main scrape                        # full scrape pipeline
  python -m src.main scrape --no-supplemental      # SSRN only
  python -m src.main scrape --force                # ignore incremental cache
  python -m src.main scrape --notify               # send Slack/email after scrape
  python -m src.main export                        # export DB to CSV + JSON
  python -m src.main export --active-only          # exclude expired records
  python -m src.main summary                       # generate Markdown summary
  python -m src.main recommend --topic "..."       # match topic to open CFPs
  python -m src.main recommend --topic-file topic.txt
  python -m src.main recommend --save-profile name # save topic for reuse
  python -m src.main recommend --profile name      # load saved topic profile
  python -m src.main profiles                      # list saved topic profiles
  python -m src.main stats                         # print DB statistics
  python -m src.main expire                        # re-mark expired records
  python -m src.main search --query "earnings management"
  python -m src.main search --venue JAR --status open
  python -m src.main search --type "Special Issue" --export outputs/si.csv
"""

from __future__ import annotations

import argparse
import logging
import sys
from datetime import datetime
from pathlib import Path
from typing import List, Optional

from . import config
from .dedupe import deduplicate
from .notifier import notify_new_records, notify_recommendations
from .profiles import ProfileStore
from .run_state import RunState
from .exporters import CSVExporter, JSONExporter, MarkdownExporter
from .models import CFPRecord
from .parsers import (
    SSRNDetailParser,
    SSRNListingParser,
    SupplementalPageParser,
    is_relevant_announcement,
)
from .recommender import Recommender
from .scraper import SSRNScraper
from .storage import CFPStorage

# ── Logging ───────────────────────────────────────────────────────────────────

def _setup_logging(verbose: bool = False):
    from logging.handlers import RotatingFileHandler
    level = logging.DEBUG if verbose else logging.INFO
    fmt = logging.Formatter(
        "%(asctime)s  %(levelname)-8s  %(name)s  %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    root = logging.getLogger()
    root.setLevel(level)

    # Console handler
    ch = logging.StreamHandler()
    ch.setLevel(level)
    ch.setFormatter(fmt)
    root.addHandler(ch)

    # Rotating file handler
    try:
        fh = RotatingFileHandler(
            config.LOG_FILE,
            maxBytes=config.LOG_MAX_BYTES,
            backupCount=config.LOG_BACKUP_COUNT,
            encoding="utf-8",
        )
        fh.setLevel(logging.DEBUG)   # always log debug to file
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except Exception as exc:
        logging.warning("Could not open log file %s: %s", config.LOG_FILE, exc)

    # Quiet noisy libs
    for lib in ("urllib3", "requests", "charset_normalizer"):
        logging.getLogger(lib).setLevel(logging.WARNING)


# ── Scrape pipeline ───────────────────────────────────────────────────────────

def run_scrape(
    storage: CFPStorage,
    include_supplemental: bool = True,
    force: bool = False,
    verbose: bool = False,
) -> tuple[List[CFPRecord], List[CFPRecord]]:
    """
    Full scrape pipeline. Returns (new_records, updated_records).

    force=True ignores the incremental cache and re-fetches everything.
    """
    scraper = SSRNScraper()
    listing_parser = SSRNListingParser()
    detail_parser = SSRNDetailParser()
    supplemental_parser = SupplementalPageParser()
    state = RunState()

    # Incremental: skip if fetched within 7 days (overridden by --force)
    max_age = 0.0 if force else 168.0

    all_raw: List[CFPRecord] = []

    # ── 1. SSRN ARN listing pages ──────────────────────────────────────────
    if state.should_fetch(config.SSRN_ARN_URL, max_age_hours=max_age):
        listing_pages = scraper.get_announcement_list_pages()
        stubs: List[dict] = []
        for page_url, page_html in listing_pages:
            stubs.extend(listing_parser.parse(page_html, page_url))
        state.mark_fetched(config.SSRN_ARN_URL)
    else:
        hours = state.hours_since_last_run()
        logging.getLogger(__name__).info(
            "Skipping SSRN ARN (last fetched %.1fh ago). Use --force to override.",
            hours or 0,
        )
        stubs = []

    logging.getLogger(__name__).info("Processing %d SSRN stubs...", len(stubs))

    for stub in stubs:
        detail_html = scraper.get_announcement_detail(stub["url"])
        if not detail_html:
            continue
        record = detail_parser.parse(detail_html, stub["url"], stub)
        if record and is_relevant_announcement(record):
            all_raw.append(record)

    # ── 2. Supplemental sources ────────────────────────────────────────────
    if include_supplemental:
        supplemental_pages = scraper.get_supplemental_pages()
        for page_url, page_html, venue_abbr in supplemental_pages:
            records = supplemental_parser.parse(page_html, page_url, venue_abbr)
            relevant = [r for r in records if is_relevant_announcement(r)]
            all_raw.extend(relevant)
            state.mark_fetched(page_url)

    # ── 3. Deduplicate ─────────────────────────────────────────────────────
    deduped = deduplicate(all_raw)
    logging.getLogger(__name__).info(
        "After dedup: %d records (from %d raw)", len(deduped), len(all_raw)
    )

    # ── 4. Upsert to storage ────────────────────────────────────────────────
    new_records: List[CFPRecord] = []
    updated_records: List[CFPRecord] = []
    for rec in deduped:
        _id, is_new = storage.upsert(rec)
        if is_new:
            new_records.append(rec)
        else:
            updated_records.append(rec)

    # ── 5. Mark expired ─────────────────────────────────────────────────────
    expired_count = storage.expire_past_deadlines()

    # ── 6. Persist run state ─────────────────────────────────────────────────
    state.mark_full_run()
    state.save()

    logging.getLogger(__name__).info(
        "Scrape complete. New: %d, Updated: %d, Newly expired: %d",
        len(new_records), len(updated_records), expired_count,
    )
    return new_records, updated_records


# ── CLI handlers ──────────────────────────────────────────────────────────────

def cmd_scrape(args, storage: CFPStorage):
    new, updated = run_scrape(
        storage,
        include_supplemental=not args.no_supplemental,
        force=getattr(args, "force", False),
        verbose=args.verbose,
    )
    print(f"\n  New records    : {len(new)}")
    print(f"  Updated records: {len(updated)}")
    state = RunState()
    rs = state.summary()
    print(f"  Last full run  : {rs['last_full_run']}")
    stats = storage.stats()
    print(f"  DB total       : {stats['total']}")
    print(f"  By status      : {stats['by_status']}")

    if getattr(args, "notify", False):
        notify_new_records(new, updated)
        print("  Notifications  : sent")


def cmd_export(args, storage: CFPStorage):
    active_only = getattr(args, "active_only", False)
    records = storage.get_all(include_expired=not active_only)
    csv_path = CSVExporter().export(records)
    json_path = JSONExporter().export(records)
    label = " (active only)" if active_only else ""
    print(f"  CSV{label}  → {csv_path}")
    print(f"  JSON{label} → {json_path}")


def cmd_summary(args, storage: CFPStorage):
    all_records = storage.get_all(include_expired=True)
    recent = storage.get_recently_updated(limit=50)
    # Approximate new vs updated: treat recently scraped as "new"
    # For a more precise split, compare created_at == updated_at
    new_records = [r for r in recent if r.created_at == r.updated_at]
    updated_records = [r for r in recent if r.created_at != r.updated_at]
    md_path = MarkdownExporter().export(new_records, updated_records, all_records)
    print(f"  Summary → {md_path}")


def cmd_recommend(args, storage: CFPStorage):
    store = ProfileStore()

    # Resolve topic: --profile > --topic-file > --topic
    if getattr(args, "profile", None):
        topic = store.load(args.profile)
        if not topic:
            print(f"ERROR: profile '{args.profile}' not found. Run 'profiles' to list saved profiles.", file=sys.stderr)
            sys.exit(1)
        print(f"  Using saved profile: '{args.profile}'")
    elif getattr(args, "topic_file", None):
        topic_path = Path(args.topic_file)
        if not topic_path.exists():
            print(f"ERROR: topic file not found: {topic_path}", file=sys.stderr)
            sys.exit(1)
        topic = topic_path.read_text(encoding="utf-8").strip()
    elif getattr(args, "topic", None):
        topic = args.topic
    else:
        print("ERROR: provide --topic, --topic-file, or --profile", file=sys.stderr)
        sys.exit(1)

    # Optionally save this topic as a named profile for future reuse
    if getattr(args, "save_profile", None):
        path = store.save(args.save_profile, topic)
        print(f"  Profile '{args.save_profile}' saved → {path}")

    mode = args.mode or "broad"
    top_n = int(args.top_n or config.TOP_N_RECOMMENDATIONS)
    include_expired = getattr(args, "include_expired", False)

    records = storage.get_all(include_expired=include_expired)
    active = [r for r in records if r.status != "expired"] if not include_expired else records

    if not active:
        print("No active records found. Run 'scrape' first.")
        return

    venue_type = getattr(args, "venue_type", None)
    rec = Recommender()
    results = rec.recommend(
        topic=topic, records=active, mode=mode, top_n=top_n, venue_type_pref=venue_type
    )

    output = rec.print_results(results, topic=topic)

    if getattr(args, "output", None):
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(output, encoding="utf-8")
        print(f"\n  Saved to: {out_path}")

    if getattr(args, "save_json", None):
        json_path = Path(args.save_json)
        rec.save_results(results, json_path)
        print(f"  JSON saved to: {json_path}")

    if getattr(args, "notify", False):
        notify_recommendations(topic, results)
        print("  Notifications  : sent")


def cmd_profiles(args, storage: CFPStorage):
    store = ProfileStore()
    profiles = store.list_profiles()
    if not profiles:
        print("  No saved profiles. Use: recommend --topic '...' --save-profile <name>")
        return
    print(f"\n  {'NAME':<24} {'SAVED AT':<22} TOPIC PREVIEW")
    print("  " + "-" * 80)
    for p in profiles:
        print(f"  {p['name']:<24} {p['saved_at']:<22} {p['topic_preview']}")


def cmd_stats(args, storage: CFPStorage):
    stats = storage.stats()
    print(f"\n  Total records : {stats['total']}")
    print(f"\n  By status:")
    for status, count in sorted(stats["by_status"].items()):
        print(f"    {status:12s}: {count}")
    print(f"\n  By type:")
    for ann_type, count in sorted(stats["by_type"].items()):
        print(f"    {(ann_type or 'None'):30s}: {count}")


def cmd_search(args, storage: CFPStorage):
    """
    Search stored records by keyword, venue, type, or status.

    Examples:
      python -m src.main search --query "earnings management"
      python -m src.main search --venue JAR
      python -m src.main search --type "Special Issue"
      python -m src.main search --status open --venue AJPT
    """
    records = storage.search(
        query=getattr(args, "query", "") or "",
        venue=getattr(args, "venue", None),
        announcement_type=getattr(args, "type", None),
        status=getattr(args, "status", None),
        include_expired=getattr(args, "include_expired", False),
    )

    if not records:
        print("  No records matched your search criteria.")
        return

    print(f"\n  Found {len(records)} record(s):\n")
    print(f"  {'#':<4} {'VENUE':<18} {'TYPE':<20} {'DEADLINE':<12} {'STATUS':<10} TITLE")
    print("  " + "-" * 110)
    for i, rec in enumerate(records, 1):
        venue = (rec.venue_abbreviation or rec.venue_full_name or "?")[:16]
        ann_type = (rec.announcement_type or "?")[:18]
        deadline = (rec.submission_deadline or rec.submission_deadline_raw or "unknown")[:12]
        status = (rec.status or "?")[:10]
        title = rec.title[:60]
        print(f"  {i:<4} {venue:<18} {ann_type:<20} {deadline:<12} {status:<10} {title}")

    if getattr(args, "export", None):
        from .exporters import CSVExporter
        out_path = Path(args.export)
        CSVExporter().export(records, out_path)
        print(f"\n  Exported to: {out_path}")


def cmd_expire(args, storage: CFPStorage):
    count = storage.expire_past_deadlines()
    print(f"  Marked {count} record(s) as expired.")


# ── Argument parser ───────────────────────────────────────────────────────────

def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="cfp-monitor",
        description="Monitor CFPs, special issues, and conference calls for accounting/IS venues.",
    )
    parser.add_argument("--verbose", "-v", action="store_true", help="Enable debug logging")
    parser.add_argument("--db", help="Path to SQLite database (overrides config)", default=None)

    subs = parser.add_subparsers(dest="command", required=True)

    # scrape
    p_scrape = subs.add_parser("scrape", help="Fetch and store new announcements")
    p_scrape.add_argument(
        "--no-supplemental", action="store_true",
        help="Skip supplemental journal/conference pages (SSRN only)"
    )
    p_scrape.add_argument(
        "--force", action="store_true",
        help="Ignore incremental cache and re-fetch all sources"
    )
    p_scrape.add_argument(
        "--notify", action="store_true",
        help="Send Slack/email notifications for new/updated records"
    )

    # export
    p_export = subs.add_parser("export", help="Export records to CSV and JSON")
    p_export.add_argument(
        "--active-only", action="store_true",
        help="Exclude expired records from export"
    )

    # summary
    subs.add_parser("summary", help="Generate Markdown weekly summary")

    # recommend
    p_rec = subs.add_parser("recommend", help="Match a research topic to open CFPs")
    p_rec.add_argument("--topic", help="Research topic as a string")
    p_rec.add_argument("--topic-file", dest="topic_file", help="Path to a .txt file containing the research topic")
    p_rec.add_argument("--profile", help="Load a previously saved topic profile by name")
    p_rec.add_argument("--save-profile", dest="save_profile", help="Save the topic as a named profile for future reuse")
    p_rec.add_argument("--mode", choices=["strict", "broad"], default="broad")
    p_rec.add_argument(
        "--venue-type", dest="venue_type", choices=["journal", "conference"],
        help="Soft preference: score journal or conference opportunities higher"
    )
    p_rec.add_argument("--top-n", dest="top_n", type=int, default=config.TOP_N_RECOMMENDATIONS)
    p_rec.add_argument("--include-expired", dest="include_expired", action="store_true", help="Include expired items")
    p_rec.add_argument("--output", help="Save Markdown output to this path")
    p_rec.add_argument("--save-json", dest="save_json", help="Save JSON results to this path")
    p_rec.add_argument("--notify", action="store_true", help="Send Slack/email with top recommendations")

    # profiles
    subs.add_parser("profiles", help="List all saved topic profiles")

    # stats
    subs.add_parser("stats", help="Print database statistics")

    # search
    p_search = subs.add_parser("search", help="Search stored records by keyword / venue / type")
    p_search.add_argument("--query", "-q", help="Keyword to search in title, abstract, keywords")
    p_search.add_argument("--venue", help="Filter by venue abbreviation (e.g. JAR, AJPT)")
    p_search.add_argument("--type", help="Filter by announcement type (Call for Papers, Special Issue, …)")
    p_search.add_argument("--status", help="Filter by status (open, upcoming, expired, unclear)")
    p_search.add_argument(
        "--include-expired", dest="include_expired", action="store_true",
        help="Include expired records in search results"
    )
    p_search.add_argument("--export", help="Export matching records to this CSV path")

    # expire
    subs.add_parser("expire", help="Mark past-deadline records as expired")

    return parser


# ── Entry point ───────────────────────────────────────────────────────────────

def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    _setup_logging(getattr(args, "verbose", False))

    db_path = Path(args.db) if args.db else None
    storage = CFPStorage(db_path=db_path)

    dispatch = {
        "scrape": cmd_scrape,
        "export": cmd_export,
        "summary": cmd_summary,
        "recommend": cmd_recommend,
        "profiles": cmd_profiles,
        "stats": cmd_stats,
        "expire": cmd_expire,
        "search": cmd_search,
    }

    fn = dispatch.get(args.command)
    if fn:
        fn(args, storage)
    else:
        parser.print_help()


if __name__ == "__main__":
    main()
