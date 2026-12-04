"""Extract article event candidates (heuristic + structured AI) — Phase B idempotent path."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from gni.events.fingerprint import (
    CANDIDATE_SCHEMA_VERSION,
    FingerprintCard,
    normalize_action_key,
    tokenize,
    valid_action_key,
    valid_actor_key,
)
from gni.events.geo import guess_location_from_text
from gni.infrastructure.models import Article, ArticleAnalysis, ArticleEventCandidate
from gni.metrics.definitions import CHINA_INCLUDE_LEVELS
from gni.metrics.service import _latest_analyses

# Patterns: "X announces Y", "X signs Y with Z", Chinese titles
_EN_PATTERNS = [
    re.compile(
        r"(?P<actor>[A-Z][\w\.\-]+(?:\s+[A-Z][\w\.\-]+){0,3})\s+"
        r"(?P<action>announces?|unveils?|signs?|launches?|approves?|sanctions?|"
        r"warns?|accuses?|meets?|visits?|invests?|responds?|denies?|buys?|purchases?)\s+"
        r"(?:to\s+|on\s+|against\s+)?(?P<object>.{3,80})",
        re.I,
    ),
    re.compile(
        r"(?P<object>.{3,60})\s*:\s*(?P<actor>[A-Z][\w\.\-]+(?:\s+[A-Z][\w\.\-]+){0,2})\s+"
        r"(?P<action>announces?|unveils?|signs?)",
        re.I,
    ),
    # Hard-news election / referendum headlines (actor optional).
    re.compile(
        r"(?P<actor>[A-Z][\w\.\-]+(?:\s+[A-Z][\w\.\-]+){0,3})?\s*"
        r"(?P<action>elections?|votes?|voted|referendum|polls?|kommunalwahlen|wahlen?|选举|公投|投票)\b"
        r"(?P<object>.{0,80})",
        re.I,
    ),
]

_CLEAR_ACTION_TOKENS = frozenset(
    {
        "announce",
        "announces",
        "announced",
        "unveil",
        "unveils",
        "sign",
        "signs",
        "signed",
        "sanction",
        "sanctions",
        "launch",
        "launches",
        "visit",
        "visits",
        "meet",
        "meets",
        "warn",
        "warns",
        "approve",
        "approves",
        "invest",
        "invests",
        "accuse",
        "accuses",
        "respond",
        "responds",
        "deny",
        "denies",
        "denied",
        "buy",
        "buys",
        "buying",
        "purchase",
        "purchases",
        "purchasing",
        "vote",
        "votes",
        "voted",
        "election",
        "elections",
        "referendum",
        "poll",
        "polls",
        "wahl",
        "wahlen",
        "宣布",
        "签署",
        "制裁",
        "访问",
        "会晤",
        "选举",
        "公投",
        "投票",
    }
)

_HARD_NEWS_TITLE_RE = re.compile(
    r"(election|elections|referendum|vote|votes|voted|poll|polls|mayor|"
    r"wahl|wahlen|kommunalwahlen|选举|公投|投票|选战)",
    re.IGNORECASE,
)

# Primary-outcome actions only — reaction/statement facets that merely *mention*
# an election in summary must not suppress title-derived hard-news retention.
_HARD_NEWS_OUTCOME_ACTION_RE = re.compile(
    r"(elect(?:ion|ions|ed)?|vote[sd]?|voting|referendum|ballot|polls?|"
    r"won|win|gains?|concede[sd]?|wahlen?|kommunal|选举|公投|投票|选战)",
    re.IGNORECASE,
)
_HARD_NEWS_NON_OUTCOME_ACTION_KEYS = frozenset(
    {"RESPOND", "WARN", "SANCTION", "ACCUSE", "MEET", "VISIT", "INVEST"}
)

PROMPT_VERSION = "deterministic_v0.2"


def _china_spans_from_analysis(structured: dict[str, Any] | None) -> list[str]:
    if not structured:
        return []
    spans = structured.get("china_spans") or structured.get("relevance_spans") or []
    out: list[str] = []
    for s in spans:
        if isinstance(s, str):
            out.append(s)
        elif isinstance(s, dict):
            q = s.get("quote") or s.get("text") or s.get("span")
            if q:
                out.append(str(q))
    return out[:5]


def _has_clear_action_signal(title: str | None) -> bool:
    if not title:
        return False
    for tok in re.findall(r"[A-Za-z\u4e00-\u9fff]+", title):
        if tok.lower() in _CLEAR_ACTION_TOKENS:
            return True
        if normalize_action_key(tok) and tok.lower() in _CLEAR_ACTION_TOKENS:
            return True
    # Pattern match also counts as a clear action signal.
    return any(p.search(title) for p in _EN_PATTERNS)


def heuristic_extract(
    *,
    article_id: str,
    title: str,
    published_at: datetime | None,
    spans: list[str] | None = None,
    analysis_id: str | None = None,
    article_version_id: str | None = None,
) -> list[FingerprintCard]:
    """Weak candidates from title (+ china spans).

    Title-only fallback creates a formal candidate only when a clear action signal is present.
    Does not fabricate actor/action when signals are absent.
    """
    text = title or ""
    for span in spans or []:
        if span and span not in text:
            text = f"{text}. {span}"

    cards: list[FingerprintCard] = []
    for pat in _EN_PATTERNS:
        m = pat.search(title or "")
        if not m:
            continue
        actor = (m.groupdict().get("actor") or "").strip(" .,;:")
        action = (m.groupdict().get("action") or "").strip()
        obj = (m.groupdict().get("object") or "").strip(" .,;:")
        loc_label, loc_cid = guess_location_from_text(text)
        cards.append(
            FingerprintCard(
                article_id=article_id,
                actor=actor or None,
                action=action or None,
                object=obj or None,
                event_type=None,
                location_label=loc_label,
                location_country_id=loc_cid,
                summary=(title or "")[:280],
                published_at=published_at,
                confidence=0.55,
                evidence={"title": title, "match": m.group(0)[:200]},
                analysis_id=analysis_id,
                article_version_id=article_version_id,
            )
        )
        break  # first pattern wins for MVP

    if cards:
        return cards

    # Title-only fallback: require a clear action signal; never fabricate actor/action.
    if not _has_clear_action_signal(title):
        return []

    action_surface: str | None = None
    for tok in re.findall(r"[A-Za-z\u4e00-\u9fff]+", title or ""):
        if tok.lower() in _CLEAR_ACTION_TOKENS:
            action_surface = tok
            break
    toks = tokenize(title)
    obj_toks = sorted(toks - {"china", "chinese", "beijing"})[:8]
    loc_label, loc_cid = guess_location_from_text(text)
    # Actor only when the title literally mentions a known surface (no fabricated mapping).
    actor = None
    low = (title or "").lower()
    if "china" in low or "chinese" in low or "beijing" in low:
        actor = "China"
    elif "taiwan" in low or "台北" in (title or "") or "台湾" in (title or "") or "台灣" in (title or ""):
        actor = "Taiwan"
    elif "south korea" in low or "seoul" in low:
        actor = "South Korea"
    elif "indonesia" in low and ("eu" in low or "european" in low):
        actor = "European Union"
    cards.append(
        FingerprintCard(
            article_id=article_id,
            actor=actor,
            action=action_surface,
            object=" ".join(obj_toks) if obj_toks else (title or "")[:120],
            location_label=loc_label,
            location_country_id=loc_cid,
            summary=(title or "")[:280],
            published_at=published_at,
            confidence=0.35,
            evidence={"title": title, "mode": "fallback_clear_action"},
            analysis_id=analysis_id,
            article_version_id=article_version_id,
        )
    )
    return cards


def _candidate_content_key(card: FingerprintCard) -> str:
    """Stable content identity for idempotent persistence (no DB unique constraint added)."""
    fp = card.to_fingerprint_dict()
    # Prefer fingerprint_hash when present; else compose from preserved NL fields.
    if fp.get("fingerprint_hash"):
        return str(fp["fingerprint_hash"])
    parts = [
        str(fp.get("actor") or ""),
        str(fp.get("action") or ""),
        str(fp.get("object") or ""),
        str(fp.get("summary") or ""),
        str(fp.get("event_time") or ""),
        str((fp.get("qualifiers") or {}).get("event_relation") or ""),
        str(fp.get("completeness") or ""),
    ]
    return "|".join(parts)


def persist_candidates(session: Session, cards: list[FingerprintCard]) -> int:
    """Idempotent write: skip rows that already exist for (article_id, content key, schema)."""
    if not cards:
        return 0
    article_ids = {c.article_id for c in cards}
    existing_rows = list(
        session.scalars(
            select(ArticleEventCandidate).where(ArticleEventCandidate.article_id.in_(article_ids))
        ).all()
    )
    existing_keys: set[tuple[str, str, str]] = set()
    for row in existing_rows:
        fp = row.fingerprint or {}
        key = str(fp.get("fingerprint_hash") or "")
        if not key:
            key = "|".join(
                [
                    str(fp.get("actor") or ""),
                    str(fp.get("action") or ""),
                    str(fp.get("object") or ""),
                    str(fp.get("summary") or ""),
                    str(fp.get("event_time") or ""),
                    str((fp.get("qualifiers") or {}).get("event_relation") or ""),
                    str(fp.get("completeness") or ""),
                ]
            )
        existing_keys.add((row.article_id, key, row.schema_version or ""))

    n = 0
    for card in cards:
        content_key = _candidate_content_key(card)
        schema = CANDIDATE_SCHEMA_VERSION
        ident = (card.article_id, content_key, schema)
        if ident in existing_keys:
            continue
        # Also skip if an older schema already holds the same content for this article.
        legacy = (card.article_id, content_key, "event_fingerprint_v0.1")
        if legacy in existing_keys or (card.article_id, content_key, "") in existing_keys:
            continue
        session.add(
            ArticleEventCandidate(
                id=str(uuid4()),
                article_id=card.article_id,
                article_version_id=card.article_version_id,
                analysis_id=card.analysis_id,
                fingerprint=card.to_fingerprint_dict(),
                evidence=card.evidence,
                schema_version=schema,
                prompt_version=PROMPT_VERSION,
                confidence=card.confidence,
            )
        )
        existing_keys.add(ident)
        n += 1
    return n


def _recover_fields_from_context(
    *,
    actor: str | None,
    action: str | None,
    obj: str | None,
    summary: str | None,
    title: str | None,
    spans: list[str] | None,
) -> tuple[str | None, str | None, str | None]:
    """Deterministic field recovery only — never fabricate actor/action."""
    if not action:
        hay = " ".join(x for x in [summary, title, *(spans or [])] if x)
        for tok in re.findall(r"[A-Za-z\u4e00-\u9fff]+", hay or ""):
            if tok.lower() in _CLEAR_ACTION_TOKENS:
                action = tok
                break
    if not obj:
        if summary and summary.strip():
            obj = summary.strip()[:120]
        elif spans:
            obj = spans[0][:120]
    # Actor: only recover when title/summary literally contains a known alias surface —
    # still goes through normalize later; we do not invent a country.
    if not actor:
        hay = f"{summary or ''} {title or ''}"
        low = hay.lower()
        for surface in ("united states", "washington", "beijing", "china", "chinese", "russia", "moscow"):
            if surface in low:
                actor = surface.title() if surface != "u.s." else "United States"
                break
    return actor, action, obj


def extract_from_structured_candidates(
    *,
    article_id: str,
    structured: dict[str, Any] | None,
    published_at: datetime | None,
    analysis_id: str | None = None,
    article_version_id: str | None = None,
    title: str | None = None,
) -> list[FingerprintCard]:
    """Consume Article Intelligence event_candidates[]; never fill NULL event_time with published_at.

    Missing actor_key/action_key do not independently invalidate a candidate.
    background_reference cards are kept as contextual (completeness=background), not auto-new-events.
    unrelated is excluded.
    """
    if not isinstance(structured, dict):
        return []
    raw_cands = structured.get("event_candidates")
    if not isinstance(raw_cands, list) or not raw_cands:
        return []
    spans = _china_spans_from_analysis(structured)
    cards: list[FingerprintCard] = []
    for item in raw_cands:
        if not isinstance(item, dict):
            continue
        relation = str(item.get("event_relation") or "new_event_candidate").strip().lower()
        if relation == "unrelated":
            continue
        actor = str(item.get("actor") or "").strip() or None
        action = str(item.get("action") or "").strip() or None
        obj = str(item.get("object") or "").strip() or None
        target = str(item.get("target") or "").strip() or None
        summary = str(item.get("summary") or "").strip() or None
        if not (actor or action or obj or summary):
            continue
        # Deterministic recovery of missing NL fields (never fabricates when no signal).
        actor, action, obj = _recover_fields_from_context(
            actor=actor,
            action=action,
            obj=obj,
            summary=summary,
            title=title,
            spans=spans,
        )
        et_raw = item.get("event_time")
        event_time: datetime | None = None
        if isinstance(et_raw, str) and et_raw.strip():
            try:
                event_time = datetime.fromisoformat(et_raw.strip().replace("Z", "+00:00"))
            except ValueError:
                event_time = None
        loc_raw = str(item.get("location") or "").strip() or None
        loc_label, loc_cid = guess_location_from_text(loc_raw or summary or "")
        # Pass through optional identity anchors when upstream already provides them
        # (no schema migration; stored in JSON evidence/qualifiers only).
        instrument = (
            str(item.get("instrument") or item.get("policy_instrument") or "").strip() or None
        )
        raw_refs = item.get("reference_ids") or item.get("event_evidence_refs") or []
        if isinstance(raw_refs, str):
            raw_refs = [raw_refs]
        reference_ids = [str(r).strip() for r in raw_refs if str(r).strip()]
        qualifiers: dict[str, Any] = {"event_relation": relation}
        if instrument:
            qualifiers["instrument"] = instrument
        if reference_ids:
            qualifiers["reference_ids"] = reference_ids
        cards.append(
            FingerprintCard(
                article_id=article_id,
                actor=actor,
                action=action,
                object=obj,
                target=target,
                event_type=None,
                location_label=loc_raw or loc_label,
                location_country_id=loc_cid,
                qualifiers=qualifiers,
                summary=(summary or f"{actor or ''} {action or ''} {obj or ''}".strip())[:280],
                event_time=event_time,  # Explicitly None when unknown — never published_at
                published_at=published_at,
                confidence=float(item.get("confidence") or 0.55),
                evidence={
                    "mode": "article_intelligence_v2",
                    "event_relation": relation,
                    "event_evidence_refs": list(item.get("event_evidence_refs") or []),
                    "instrument": instrument,
                    "reference_ids": reference_ids,
                    "raw_actor": item.get("actor"),
                    "raw_action": item.get("action"),
                    "raw_object": item.get("object"),
                    "raw_target": item.get("target"),
                    "title": title,
                },
                analysis_id=analysis_id,
                article_version_id=article_version_id,
                llm_actor_key=valid_actor_key(item.get("actor_key")),
                llm_action_key=valid_action_key(item.get("action_key")),
            )
        )
    # Hard-news retention: when the title clearly reports an election/referendum/vote but
    # structured candidates only captured side mentions (or unrelated complete facets),
    # keep a title-derived candidate so syndication/cluster matching is not starved.
    return maybe_augment_hard_news_title_cards(
        cards,
        article_id=article_id,
        title=title,
        published_at=published_at,
        spans=spans,
        analysis_id=analysis_id,
        article_version_id=article_version_id,
    )


def _is_primary_hard_news_outcome_card(card: FingerprintCard) -> bool:
    """True only for primary vote/election/referendum outcome facets."""
    if card.is_background:
        return False
    if card.action_key in _HARD_NEWS_NON_OUTCOME_ACTION_KEYS:
        return False
    if card.action_key == "VOTE":
        return True
    # Require the outcome cue on the action surface — not summary alone —
    # so "respond to Taiwan local election results" does not count.
    return bool(_HARD_NEWS_OUTCOME_ACTION_RE.search(card.action or ""))


_REUNIFICATION_SIDE_RE = re.compile(r"(reunif|re\-unif|统一|統一)", re.IGNORECASE)


def _demote_reunification_side_facets(
    cards: list[FingerprintCard],
    *,
    title: str | None,
) -> list[FingerprintCard]:
    """On election/referendum headlines, demote embedded reunification reaction facets.

    Prevents multi-facet election packages from auto-merging into pure reunification
    statement articles via a secondary RESPOND card.
    """
    if not title or not _HARD_NEWS_TITLE_RE.search(title):
        return cards
    if _REUNIFICATION_SIDE_RE.search(title):
        return cards
    out: list[FingerprintCard] = []
    for c in cards:
        blob = f"{c.action or ''} {c.object or ''} {c.summary or ''}"
        if c.action_key in {"RESPOND", "WARN", "ACCUSE"} and _REUNIFICATION_SIDE_RE.search(blob):
            quals = dict(c.qualifiers or {})
            quals["event_relation"] = "background_reference"
            c.qualifiers = quals
            ev = dict(c.evidence or {})
            ev["demote"] = "reunification_side_facet"
            c.evidence = ev
        out.append(c)
    return out


def maybe_augment_hard_news_title_cards(
    cards: list[FingerprintCard],
    *,
    article_id: str,
    title: str | None,
    published_at: datetime | None = None,
    spans: list[str] | None = None,
    analysis_id: str | None = None,
    article_version_id: str | None = None,
) -> list[FingerprintCard]:
    """Append a title-derived hard-news outcome card when structured facets lack one."""
    cards = _demote_reunification_side_facets(cards, title=title)
    if not title or not _HARD_NEWS_TITLE_RE.search(title):
        return cards
    if any(_is_primary_hard_news_outcome_card(c) for c in cards):
        return cards
    out = list(cards)
    for h in heuristic_extract(
        article_id=article_id,
        title=title,
        published_at=published_at,
        spans=spans,
        analysis_id=analysis_id,
        article_version_id=article_version_id,
    ):
        if h.is_background:
            continue
        h.evidence = {
            **(h.evidence or {}),
            "title": title,
            "augment": "hard_news_title",
        }
        out.append(h)
    return out


def extract_for_articles(
    session: Session,
    *,
    article_ids: list[str] | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    """Extract and idempotently persist candidates for China-set articles."""
    q = select(Article).where(
        Article.exclude_from_metrics.is_(False),
        Article.china_relevance_level.in_(list(CHINA_INCLUDE_LEVELS)),
    )
    if article_ids:
        q = q.where(Article.id.in_(article_ids))
    articles = list(session.scalars(q.limit(limit)).all())
    analyses = _latest_analyses(session, [a.id for a in articles])
    written = 0
    skipped = 0
    cards_out: list[FingerprintCard] = []
    for a in articles:
        analysis: ArticleAnalysis | None = analyses.get(a.id)
        structured = (analysis.structured_result if analysis else None) or {}
        cards = extract_from_structured_candidates(
            article_id=a.id,
            structured=structured,
            published_at=a.published_at,
            analysis_id=analysis.id if analysis else None,
            article_version_id=analysis.article_version_id if analysis else None,
            title=a.title,
        )
        if not cards:
            spans = _china_spans_from_analysis(structured)
            cards = heuristic_extract(
                article_id=a.id,
                title=a.title or "",
                published_at=a.published_at,
                spans=spans,
                analysis_id=analysis.id if analysis else None,
                article_version_id=analysis.article_version_id if analysis else None,
            )
        before = written
        written += persist_candidates(session, cards)
        skipped += max(0, len(cards) - (written - before))
        cards_out.extend(cards)
    session.flush()
    return {
        "articles": len(articles),
        "candidates_written": written,
        "candidates_skipped_idempotent": skipped,
        "cards": cards_out,
    }


def _card_from_row(row: ArticleEventCandidate, article: Article) -> FingerprintCard:
    fp = row.fingerprint or {}
    loc = fp.get("location") or {}
    et = fp.get("event_time")
    event_time = None
    if isinstance(et, str):
        try:
            event_time = datetime.fromisoformat(et.replace("Z", "+00:00"))
        except ValueError:
            event_time = None
    evidence = dict(row.evidence or {})
    if article.title and not evidence.get("title"):
        evidence["title"] = article.title
    return FingerprintCard(
        article_id=article.id,
        actor=fp.get("actor"),
        action=fp.get("action"),
        object=fp.get("object"),
        target=fp.get("target"),
        event_type=fp.get("event_type"),
        location_label=loc.get("label"),
        location_country_id=loc.get("country_id"),
        qualifiers=fp.get("qualifiers") or {},
        summary=fp.get("summary"),
        event_time=event_time,
        published_at=article.published_at or article.first_seen_at,
        confidence=row.confidence or 0.5,
        evidence=evidence,
        analysis_id=row.analysis_id,
        article_version_id=row.article_version_id,
        llm_actor_key=valid_actor_key(fp.get("llm_actor_key")),
        llm_action_key=valid_action_key(fp.get("llm_action_key")),
    )


def load_latest_cards(session: Session, *, limit_articles: int = 500) -> list[FingerprintCard]:
    """Rebuild cards from persisted candidates (deduped) or structured/heuristic on the fly.

    Prefers structured_result when no candidate rows exist (avoids silent heuristic-only reload).
    Loads distinct content keys per article rather than a hard latest-3 truncate.
    """
    articles = list(
        session.scalars(
            select(Article)
            .where(
                Article.exclude_from_metrics.is_(False),
                Article.china_relevance_level.in_(list(CHINA_INCLUDE_LEVELS)),
            )
            .limit(limit_articles)
        ).all()
    )
    analyses = _latest_analyses(session, [a.id for a in articles])
    cards: list[FingerprintCard] = []
    for a in articles:
        rows = list(
            session.scalars(
                select(ArticleEventCandidate)
                .where(ArticleEventCandidate.article_id == a.id)
                .order_by(ArticleEventCandidate.created_at.desc())
            ).all()
        )
        if rows:
            seen: set[str] = set()
            for row in rows:
                card = _card_from_row(row, a)
                key = _candidate_content_key(card)
                if key in seen:
                    continue
                seen.add(key)
                cards.append(card)
                # Soft bound per article to avoid pathological growth in one rebuild.
                if len(seen) >= 12:
                    break
        else:
            analysis = analyses.get(a.id)
            structured = (analysis.structured_result if analysis else None) or {}
            structured_cards = extract_from_structured_candidates(
                article_id=a.id,
                structured=structured,
                published_at=a.published_at or a.first_seen_at,
                analysis_id=analysis.id if analysis else None,
                article_version_id=analysis.article_version_id if analysis else None,
                title=a.title,
            )
            if structured_cards:
                cards.extend(structured_cards)
            else:
                spans = _china_spans_from_analysis(structured)
                cards.extend(
                    heuristic_extract(
                        article_id=a.id,
                        title=a.title or "",
                        published_at=a.published_at or a.first_seen_at,
                        spans=spans,
                        analysis_id=analysis.id if analysis else None,
                    )
                )
    return cards
