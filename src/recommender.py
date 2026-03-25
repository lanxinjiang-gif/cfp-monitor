"""
recommender.py — Topic-to-CFP matching and ranking for CFP Monitor.

Architecture:
  TopicParser        — tokenises and enriches the user's topic string
  CFPScorer          — scores a single CFPRecord against a TopicProfile
  Recommender        — orchestrates the full recommendation pipeline

Scoring framework (weights in config.SCORING_WEIGHTS):
  topic_overlap       — TF-IDF-weighted token similarity (topic vs. CFP text)
  keyword_match       — fraction of user's explicit keywords found in CFP
  domain_overlap      — accounting / IS domain term alignment
  method_overlap      — methodological term alignment
  deadline_availability — penalise expired/unclear; reward near-term open

Fit labels:
  direct fit    — score ≥ 75
  plausible fit — score ≥ 50
  weak fit      — score < 50

Modes:
  strict  — only return score ≥ config.STRICT_MODE_THRESHOLD
  broad   — return score ≥ config.BROAD_MODE_THRESHOLD  (default)

v1.1 improvements:
  - TF-IDF-inspired term frequency weighting for topic_overlap (rewards
    rare/specific terms over common function words)
  - Venue preference scoring component (optional --venue-type flag)
  - Improved explainability: lists actual matching keywords/methods
"""

from __future__ import annotations

import logging
import re
from datetime import date
from typing import List, Optional

from . import config
from .models import CFPRecord, RecommendationResult, TopicProfile

logger = logging.getLogger(__name__)

# ── Common English stop-words (excluded from TF-IDF term weighting) ───────────
_STOP_WORDS = {
    "the", "and", "for", "that", "with", "this", "are", "has", "have",
    "was", "will", "can", "its", "our", "from", "into", "about", "how",
    "which", "when", "where", "who", "what", "why", "been", "not", "but",
    "also", "all", "any", "may", "new", "per", "use", "used", "using",
    "both", "each", "more", "such", "than", "then", "their", "there",
    "they", "these", "those", "well", "just", "very", "his", "her",
}

# ── Method vocabulary ─────────────────────────────────────────────────────────
_METHOD_TERMS = {
    "archival", "archival research", "regression", "ols", "probit", "logit",
    "difference-in-differences", "did", "instrumental variable", "iv",
    "regression discontinuity", "rdd", "event study", "panel data",
    "fixed effects", "random effects", "bayesian", "machine learning",
    "neural network", "text analysis", "nlp", "natural language processing",
    "survey", "experiment", "laboratory experiment", "field experiment",
    "qualitative", "case study", "interview", "content analysis",
    "meta-analysis", "systematic review", "simulation", "agent-based",
    "structural", "structural model", "hand-collected", "python", "r ",
    "stata", "deep learning", "transformer", "llm", "large language model",
    "embedding", "classification", "prediction",
}

# ── Topic parser ──────────────────────────────────────────────────────────────

class TopicParser:
    """Parse a free-text research topic into a structured TopicProfile."""

    def parse(self, raw_topic: str) -> TopicProfile:
        tokens = self._tokenise(raw_topic)
        method_terms = [t for t in tokens if t in _METHOD_TERMS
                        or any(t in mt for mt in _METHOD_TERMS)]
        domain_terms = [t for t in tokens
                        if t in config.ACCOUNTING_DOMAIN_TERMS
                        or t in config.IS_DOMAIN_TERMS]
        # Explicit comma/semicolon-separated keywords (treat as high-priority)
        kw_re = re.split(r"[,;|]", raw_topic)
        keywords = [k.strip().lower() for k in kw_re if len(k.strip()) > 2]

        return TopicProfile(
            raw_text=raw_topic,
            keywords=keywords,
            method_terms=list(set(method_terms)),
            domain_terms=list(set(domain_terms)),
            all_tokens=list(set(tokens)),
        )

    @staticmethod
    def _tokenise(text: str) -> list[str]:
        t = re.sub(r"[^\w\s]", " ", text.lower())
        unigrams = [tok for tok in t.split() if len(tok) >= 3]
        # bigrams
        bigrams = [f"{unigrams[i]} {unigrams[i+1]}" for i in range(len(unigrams) - 1)]
        return unigrams + bigrams


# ── CFP scorer ────────────────────────────────────────────────────────────────

class CFPScorer:
    """
    Score a CFPRecord against a TopicProfile.
    Each component returns 0–100; final score is a weighted average.

    v1.1: topic_overlap uses TF-IDF-inspired term weighting — rare/specific
    terms (not in _STOP_WORDS) receive higher weight than common terms.
    """

    W = config.SCORING_WEIGHTS

    def score(
        self,
        record: CFPRecord,
        profile: TopicProfile,
        venue_type_pref: Optional[str] = None,
    ) -> tuple[float, dict]:
        """
        Returns (final_score_0_100, score_breakdown_dict).

        venue_type_pref: optional "journal" or "conference" preference.
        When set, a venue_preference component replaces part of deadline_availability
        weighting (soft bonus, not a hard filter).
        """
        cfp_text = self._build_cfp_text(record)
        cfp_tokens = self._tokenise(cfp_text)

        components = {
            "topic_overlap": self._topic_overlap_tfidf(profile.all_tokens, cfp_tokens),
            "keyword_match": self._keyword_match(profile.keywords, cfp_text),
            "domain_overlap": self._domain_overlap(profile.domain_terms, cfp_tokens),
            "method_overlap": self._method_overlap(profile.method_terms, cfp_text),
            "deadline_availability": self._deadline_score(record),
        }

        # Optional venue-type preference bonus (does not replace weights; added as soft bonus)
        if venue_type_pref and record.source_type:
            components["venue_preference"] = (
                100.0 if record.source_type.lower() == venue_type_pref.lower() else 30.0
            )
            # Blend: venue_preference replaces 5 pp from deadline_availability
            w = dict(self.W)
            deadline_w = max(0.0, w.get("deadline_availability", 0.10) - 0.05)
            w["deadline_availability"] = deadline_w
            w["venue_preference"] = 0.05
            final = sum(w.get(k, 0) * v for k, v in components.items())
        else:
            final = sum(self.W.get(k, 0) * v for k, v in components.items())

        return round(final, 1), {k: round(v, 1) for k, v in components.items()}

    @staticmethod
    def _build_cfp_text(record: CFPRecord) -> str:
        # Title is weighted more heavily by repeating it
        parts = [
            (record.title or "") * 3,   # 3× title weight
            record.subtitle or "",
            record.abstract_or_summary or "",
            " ".join(record.topic_keywords or []),
            record.venue_full_name or "",
            record.conference_track_or_section or "",
        ]
        return " ".join(p for p in parts if p).lower()

    @staticmethod
    def _tokenise(text: str) -> set[str]:
        t = re.sub(r"[^\w\s]", " ", text.lower())
        unigrams = {tok for tok in t.split() if len(tok) >= 3}
        words = t.split()
        bigrams = {f"{words[i]} {words[i+1]}" for i in range(len(words) - 1)}
        return unigrams | bigrams

    def _topic_overlap_tfidf(self, topic_tokens: list[str], cfp_tokens: set[str]) -> float:
        """
        TF-IDF-inspired weighted overlap.

        Stop-word tokens receive weight 0.3; substantive tokens receive weight 1.0.
        Rare bigrams (length > 8) receive a 1.5× boost.
        Final score normalised to 0–100.
        """
        if not topic_tokens or not cfp_tokens:
            return 0.0

        total_weight = 0.0
        matched_weight = 0.0

        for token in topic_tokens:
            is_stop = token in _STOP_WORDS
            is_bigram = " " in token
            weight = 0.3 if is_stop else (1.5 if is_bigram and len(token) > 8 else 1.0)
            total_weight += weight
            if token in cfp_tokens:
                matched_weight += weight

        if total_weight == 0:
            return 0.0
        raw_ratio = matched_weight / total_weight
        # Scale up: a 40% weighted match → ~100 (cap at 100)
        return min(100.0, raw_ratio * 250.0)

    def _keyword_match(self, keywords: list[str], cfp_text: str) -> float:
        if not keywords:
            return 50.0  # neutral if no keywords provided
        hits = sum(1 for kw in keywords if kw.lower() in cfp_text)
        return min(100.0, (hits / len(keywords)) * 100)

    def _domain_overlap(self, domain_terms: list[str], cfp_tokens: set[str]) -> float:
        all_domain = config.ACCOUNTING_DOMAIN_TERMS | config.IS_DOMAIN_TERMS
        cfp_domain_hits = cfp_tokens & all_domain
        if not cfp_domain_hits:
            return 0.0
        if not domain_terms:
            return 40.0  # topic has no domain terms but CFP does — weak signal
        shared = sum(1 for t in domain_terms if t in cfp_tokens)
        return min(100.0, (shared / max(len(domain_terms), 1)) * 100)

    def _method_overlap(self, method_terms: list[str], cfp_text: str) -> float:
        if not method_terms:
            return 50.0  # neutral
        hits = sum(1 for m in method_terms if m in cfp_text)
        return min(100.0, (hits / len(method_terms)) * 100)

    def _deadline_score(self, record: CFPRecord) -> float:
        if record.status == "expired":
            return 0.0
        if not record.submission_deadline:
            return 40.0  # unclear — partial credit
        try:
            dl = date.fromisoformat(record.submission_deadline)
            days_left = (dl - date.today()).days
            if days_left <= 0:
                return 0.0
            elif days_left <= 14:
                return 60.0   # very soon — still available but tight
            elif days_left <= 60:
                return 100.0  # sweet spot
            elif days_left <= 180:
                return 85.0
            else:
                return 70.0   # far-future — available but less urgent
        except ValueError:
            return 40.0


# ── Explainability builder ────────────────────────────────────────────────────

class ExplainabilityBuilder:
    """Generates human-readable why_it_matches and concerns text."""

    def build(
        self,
        record: CFPRecord,
        profile: TopicProfile,
        score_breakdown: dict,
    ) -> tuple[str, str]:
        reasons = []
        concerns = []

        # Topic overlap
        if score_breakdown.get("topic_overlap", 0) >= 60:
            reasons.append("strong topical overlap between your research topic and the CFP text")
        elif score_breakdown.get("topic_overlap", 0) >= 30:
            reasons.append("moderate topical overlap with the CFP")

        # Keyword match
        if score_breakdown.get("keyword_match", 0) >= 70:
            kw_hits = [kw for kw in profile.keywords
                       if kw.lower() in (record.abstract_or_summary or "").lower()
                       or kw.lower() in (record.title or "").lower()]
            if kw_hits:
                reasons.append(f"explicit keyword matches: {', '.join(kw_hits[:5])}")

        # Domain
        if score_breakdown.get("domain_overlap", 0) >= 60:
            reasons.append("aligned accounting/IS domain focus")

        # Method
        if score_breakdown.get("method_overlap", 0) >= 60:
            method_hits = [m for m in profile.method_terms
                           if m in (record.abstract_or_summary or "").lower()]
            if method_hits:
                reasons.append(f"matching methodology: {', '.join(method_hits[:3])}")

        # Concerns
        if record.status == "expired":
            concerns.append("DEADLINE HAS PASSED — submitted only for informational reference")
        if score_breakdown.get("deadline_availability", 0) <= 60 and record.status != "expired":
            concerns.append("deadline is very near — check submission timeline carefully")
        if score_breakdown.get("topic_overlap", 0) < 30:
            concerns.append("limited direct topical overlap — broad match only")
        if not record.submission_deadline:
            concerns.append("submission deadline is unclear — verify before planning")
        if score_breakdown.get("keyword_match", 0) < 40:
            concerns.append("few explicit keyword matches — topic may be adjacent rather than central")

        why = (
            "; ".join(reasons)
            if reasons
            else "general relevance based on venue scope and domain terms"
        )
        concern = "; ".join(concerns) if concerns else "no major concerns identified"
        return why, concern


# ── Main recommender ──────────────────────────────────────────────────────────

class Recommender:
    """
    Full recommendation pipeline.

    Usage:
        rec = Recommender()
        results = rec.recommend(
            topic="AI in auditing, LLM assurance, audit quality",
            records=storage.get_all(include_expired=False),
            mode="broad",
            top_n=10,
        )
        rec.print_results(results)
    """

    def __init__(self):
        self.parser = TopicParser()
        self.scorer = CFPScorer()
        self.explainer = ExplainabilityBuilder()

    def recommend(
        self,
        topic: str,
        records: List[CFPRecord],
        mode: str = "broad",
        top_n: int = config.TOP_N_RECOMMENDATIONS,
        venue_type_pref: Optional[str] = None,
    ) -> List[RecommendationResult]:
        """
        mode: "strict" | "broad"
        venue_type_pref: optional "journal" | "conference" to apply a soft bonus
        Returns a ranked list of RecommendationResult.
        """
        if not topic.strip():
            raise ValueError("Topic string must not be empty.")
        if not records:
            logger.warning("No records to score — recommend() returning empty list.")
            return []

        threshold = (
            config.STRICT_MODE_THRESHOLD if mode == "strict"
            else config.BROAD_MODE_THRESHOLD
        )

        profile = self.parser.parse(topic)
        logger.info(
            "Scoring %d records against topic (%d tokens, venue_pref=%s).",
            len(records), len(profile.all_tokens), venue_type_pref or "none",
        )

        scored: List[tuple[float, dict, CFPRecord]] = []
        for rec in records:
            # Hard filter: expired records excluded unless broad mode and explicitly opted in
            if rec.status == "expired" and mode == "strict":
                continue
            score, breakdown = self.scorer.score(rec, profile, venue_type_pref=venue_type_pref)
            if score >= threshold:
                scored.append((score, breakdown, rec))

        # Sort descending by score
        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[:top_n]

        results: List[RecommendationResult] = []
        for rank, (score, breakdown, rec) in enumerate(top, start=1):
            why, concern = self.explainer.build(rec, profile, breakdown)
            fit_label = (
                "direct fit" if score >= 75
                else "plausible fit" if score >= 50
                else "weak fit"
            )
            results.append(
                RecommendationResult(
                    rank=rank,
                    record=rec,
                    fit_score=score,
                    fit_label=fit_label,
                    why_it_matches=why,
                    possible_concerns_or_mismatches=concern,
                    score_breakdown=breakdown,
                )
            )
        return results

    def print_results(self, results: List[RecommendationResult], topic: str = "") -> str:
        """Format results as a Markdown string. Also prints to stdout."""
        if topic:
            header = f'# Top Matches for Topic: "{topic}"\n\n'
        else:
            header = "# CFP Recommendations\n\n"

        if not results:
            body = "_No matching opportunities found._\n"
            print(header + body)
            return header + body

        lines = [header]
        for res in results:
            rec = res.record
            venue = rec.venue_abbreviation or rec.venue_full_name or "Unknown"
            deadline = rec.submission_deadline or rec.submission_deadline_raw or "Unknown"
            url = rec.original_url or rec.source_page or "N/A"

            score_parts = " | ".join(
                f"{k}: {v:.0f}" for k, v in res.score_breakdown.items()
            )

            block = (
                f"## {res.rank}. [{venue}] {rec.title[:100]}\n\n"
                f"- **Fit score:** {res.fit_score:.0f}/100 — _{res.fit_label}_\n"
                f"- **Why it matches:** {res.why_it_matches}\n"
                f"- **Possible concern:** {res.possible_concerns_or_mismatches}\n"
                f"- **Deadline:** {deadline}\n"
                f"- **Status:** {rec.status}\n"
                f"- **Type:** {rec.announcement_type}\n"
                f"- **URL:** {url}\n"
                f"- **Score breakdown:** {score_parts}\n"
            )
            lines.append(block)

        output = "\n---\n\n".join(lines)
        print(output)
        return output

    def save_results(self, results: List[RecommendationResult], path) -> None:
        """Save recommendation results as JSON."""
        import json
        from pathlib import Path
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        data = [r.to_dict() for r in results]
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, default=str)
        logger.info("Recommendations saved to %s", path)
