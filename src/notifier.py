"""
notifier.py — Slack and email notification hooks for CFP Monitor.

Activated when environment variables are set (in .env or shell):
  SLACK_WEBHOOK_URL  — send a Slack message to a channel
  EMAIL_NOTIFY_TO    — send an email summary via SMTP

Usage (called automatically by main.py after scrape):
  from .notifier import notify_new_records
  notify_new_records(new_records, updated_records)

Or call manually:
  python -m src.main notify --topic "AI auditing"
"""

from __future__ import annotations

import json
import logging
import smtplib
import urllib.request
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import List, Optional

from . import config
from .models import CFPRecord

logger = logging.getLogger(__name__)


# ── Slack ─────────────────────────────────────────────────────────────────────

def send_slack(message: str, webhook_url: Optional[str] = None) -> bool:
    """
    POST a plain-text message to a Slack incoming webhook.
    Returns True on success, False on failure.
    Set SLACK_WEBHOOK_URL in .env to enable.
    """
    url = webhook_url or config.SLACK_WEBHOOK_URL
    if not url:
        logger.debug("Slack notifications disabled (SLACK_WEBHOOK_URL not set).")
        return False

    payload = json.dumps({"text": message}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            if resp.status == 200:
                logger.info("Slack notification sent.")
                return True
            logger.warning("Slack returned status %d.", resp.status)
    except Exception as exc:
        logger.error("Slack notification failed: %s", exc)
    return False


# ── Email ─────────────────────────────────────────────────────────────────────

def send_email(subject: str, body_html: str, body_text: str = "") -> bool:
    """
    Send an HTML email via SMTP (TLS).
    Set EMAIL_NOTIFY_TO, EMAIL_SMTP_USER, EMAIL_SMTP_PASS in .env to enable.
    """
    if not config.EMAIL_NOTIFY_TO or not config.EMAIL_SMTP_USER:
        logger.debug("Email notifications disabled (EMAIL_NOTIFY_TO or EMAIL_SMTP_USER not set).")
        return False

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = config.EMAIL_FROM or config.EMAIL_SMTP_USER
    msg["To"] = config.EMAIL_NOTIFY_TO

    if body_text:
        msg.attach(MIMEText(body_text, "plain", "utf-8"))
    msg.attach(MIMEText(body_html, "html", "utf-8"))

    try:
        with smtplib.SMTP(config.EMAIL_SMTP_HOST, config.EMAIL_SMTP_PORT) as smtp:
            smtp.ehlo()
            smtp.starttls()
            smtp.login(config.EMAIL_SMTP_USER, config.EMAIL_SMTP_PASS)
            smtp.sendmail(
                config.EMAIL_SMTP_USER,
                config.EMAIL_NOTIFY_TO,
                msg.as_string(),
            )
        logger.info("Email notification sent to %s.", config.EMAIL_NOTIFY_TO)
        return True
    except Exception as exc:
        logger.error("Email notification failed: %s", exc)
    return False


# ── Notification builders ─────────────────────────────────────────────────────

def notify_new_records(
    new_records: List[CFPRecord],
    updated_records: List[CFPRecord],
) -> None:
    """
    Called after a scrape run. Sends notifications if any channels are configured
    and there are new or updated records worth reporting.
    """
    total = len(new_records) + len(updated_records)
    if total == 0:
        logger.debug("No new/updated records — skipping notifications.")
        return

    # ── Slack message ──────────────────────────────────────────────────────
    if config.SLACK_WEBHOOK_URL:
        slack_text = _build_slack_message(new_records, updated_records)
        send_slack(slack_text)

    # ── Email ──────────────────────────────────────────────────────────────
    if config.EMAIL_NOTIFY_TO:
        subject = f"CFP Monitor: {len(new_records)} new, {len(updated_records)} updated"
        html = _build_email_html(new_records, updated_records)
        plain = _build_plain_text(new_records, updated_records)
        send_email(subject, html, plain)


def notify_recommendations(
    topic: str,
    results: list,
    top_n: int = 5,
) -> None:
    """
    Optionally notify the user of top recommendation results after a recommend run.
    `results` is a list of RecommendationResult objects.
    """
    if not results:
        return
    if config.SLACK_WEBHOOK_URL:
        lines = [f"*CFP Recommendations for:* _{topic}_\n"]
        for r in results[:top_n]:
            rec = r.record
            lines.append(
                f"*{r.rank}. [{r.venue}]* {rec.title[:80]}\n"
                f"   Score: {r.fit_score:.0f}/100 ({r.fit_label}) | "
                f"Deadline: {r.deadline} | {r.source_url}"
            )
        send_slack("\n".join(lines))

    if config.EMAIL_NOTIFY_TO:
        subject = f"CFP Recommendations: {topic[:60]}"
        rows = "".join(
            f"<tr><td>{r.rank}</td><td><b>{r.venue}</b></td>"
            f"<td>{r.record.title[:80]}</td>"
            f"<td>{r.fit_score:.0f}/100</td>"
            f"<td>{r.fit_label}</td>"
            f"<td>{r.deadline}</td>"
            f"<td><a href='{r.source_url}'>{r.source_url[:60]}</a></td></tr>"
            for r in results[:top_n]
        )
        html = (
            f"<h2>Top CFP Matches for: <em>{topic}</em></h2>"
            f"<table border='1' cellpadding='4' cellspacing='0'>"
            f"<tr><th>#</th><th>Venue</th><th>Title</th><th>Score</th>"
            f"<th>Fit</th><th>Deadline</th><th>URL</th></tr>"
            f"{rows}</table>"
        )
        send_email(subject, html)


# ── Message formatters ────────────────────────────────────────────────────────

def _build_slack_message(
    new_records: List[CFPRecord],
    updated_records: List[CFPRecord],
) -> str:
    lines = ["*CFP Monitor Update*\n"]
    if new_records:
        lines.append(f"*{len(new_records)} new announcement(s):*")
        for rec in new_records[:8]:
            dl = rec.submission_deadline or rec.submission_deadline_raw or "unknown deadline"
            venue = rec.venue_abbreviation or "?"
            lines.append(f"  • [{venue}] {rec.title[:80]} — `{dl}`")
        if len(new_records) > 8:
            lines.append(f"  _...and {len(new_records) - 8} more_")
    if updated_records:
        lines.append(f"\n*{len(updated_records)} updated announcement(s):*")
        for rec in updated_records[:5]:
            venue = rec.venue_abbreviation or "?"
            lines.append(f"  • [{venue}] {rec.title[:80]}")
    return "\n".join(lines)


def _build_email_html(
    new_records: List[CFPRecord],
    updated_records: List[CFPRecord],
) -> str:
    def _rows(records: List[CFPRecord]) -> str:
        return "".join(
            f"<tr>"
            f"<td><b>{rec.venue_abbreviation or '?'}</b></td>"
            f"<td>{rec.title[:100]}</td>"
            f"<td>{rec.announcement_type or ''}</td>"
            f"<td>{rec.submission_deadline or rec.submission_deadline_raw or 'unknown'}</td>"
            f"<td>{rec.status}</td>"
            f"<td><a href='{rec.original_url or ''}'>{(rec.original_url or '')[:60]}</a></td>"
            f"</tr>"
            for rec in records
        )

    html = "<html><body style='font-family:sans-serif'>"
    html += "<h2>CFP Monitor — New Announcements</h2>"
    if new_records:
        html += (
            f"<h3>{len(new_records)} New Record(s)</h3>"
            "<table border='1' cellpadding='4' cellspacing='0' style='border-collapse:collapse'>"
            "<tr style='background:#eee'><th>Venue</th><th>Title</th><th>Type</th>"
            "<th>Deadline</th><th>Status</th><th>URL</th></tr>"
            + _rows(new_records)
            + "</table>"
        )
    if updated_records:
        html += (
            f"<h3>{len(updated_records)} Updated Record(s)</h3>"
            "<table border='1' cellpadding='4' cellspacing='0' style='border-collapse:collapse'>"
            "<tr style='background:#eee'><th>Venue</th><th>Title</th><th>Type</th>"
            "<th>Deadline</th><th>Status</th><th>URL</th></tr>"
            + _rows(updated_records)
            + "</table>"
        )
    html += "</body></html>"
    return html


def _build_plain_text(
    new_records: List[CFPRecord],
    updated_records: List[CFPRecord],
) -> str:
    lines = ["CFP Monitor Update\n", "=" * 40]
    if new_records:
        lines.append(f"\nNEW ({len(new_records)}):")
        for rec in new_records:
            lines.append(
                f"  [{rec.venue_abbreviation or '?'}] {rec.title[:80]}"
                f" | deadline: {rec.submission_deadline or 'unknown'}"
                f" | {rec.original_url or ''}"
            )
    if updated_records:
        lines.append(f"\nUPDATED ({len(updated_records)}):")
        for rec in updated_records:
            lines.append(f"  [{rec.venue_abbreviation or '?'}] {rec.title[:80]}")
    return "\n".join(lines)
