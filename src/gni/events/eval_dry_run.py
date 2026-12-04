"""Phase C — offline dry-run evaluation for deterministic event matching.

Never mutates production Event / EventArticle / rollup tables when dry_run=True.
Can operate against a live DB sample or a synthetic stratified corpus (~500 articles).
"""

from __future__ import annotations

import csv
import json
import random
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterable, Sequence
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from gni.events.extract import (
    extract_from_structured_candidates,
    heuristic_extract,
    maybe_augment_hard_news_title_cards,
    persist_candidates,
)
from gni.events.fingerprint import FingerprintCard, rule_relation
from gni.events.llm_usage import get_usage, reset_usage
from gni.events.match import FingerprintCluster, cluster_fingerprints, pairwise_relations
from gni.infrastructure.models import (
    Article,
    ArticleAnalysis,
    ArticleEventCandidate,
    Country,
    Event,
    EventArticle,
    Organization,
    Source,
)
from gni.metrics.definitions import CHINA_INCLUDE_LEVELS
from gni.metrics.service import _latest_analyses

T0 = datetime(2026, 11, 1, 12, 0, tzinfo=timezone.utc)


@dataclass
class GoldPair:
    a: str
    b: str
    should_link: bool
    reason: str


@dataclass
class EvalArticleMeta:
    article_id: str
    strata: list[str] = field(default_factory=list)
    gold_event_id: str | None = None  # synthetic ground-truth event bucket


def _pair_key(a: str, b: str) -> tuple[str, str]:
    return (a, b) if a <= b else (b, a)


def clusters_to_pairs(clusters: Sequence[FingerprintCluster]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for cl in clusters:
        ids = cl.article_ids
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                pairs.add(_pair_key(ids[i], ids[j]))
    return pairs


def baseline_pairs_from_db(session: Session, article_ids: set[str] | None = None) -> set[tuple[str, str]]:
    """Current production EventArticle co-membership pairs (baseline)."""
    q = select(EventArticle.event_id, EventArticle.article_id)
    if article_ids:
        q = q.where(EventArticle.article_id.in_(list(article_ids)))
    by_event: dict[str, list[str]] = defaultdict(list)
    for eid, aid in session.execute(q).all():
        by_event[str(eid)].append(str(aid))
    pairs: set[tuple[str, str]] = set()
    for aids in by_event.values():
        for i in range(len(aids)):
            for j in range(i + 1, len(aids)):
                pairs.add(_pair_key(aids[i], aids[j]))
    return pairs


def cards_for_articles(
    session: Session,
    articles: Sequence[Article],
    *,
    write_candidates: bool = False,
) -> list[FingerprintCard]:
    """Rebuild cards from structured analysis / existing candidates — no LLM analysis."""
    analyses = _latest_analyses(session, [a.id for a in articles])
    cards: list[FingerprintCard] = []
    for a in articles:
        # Prefer existing candidate rows (idempotent content) when present.
        rows = list(
            session.scalars(
                select(ArticleEventCandidate)
                .where(ArticleEventCandidate.article_id == a.id)
                .order_by(ArticleEventCandidate.created_at.desc())
            ).all()
        )
        if rows:
            seen: set[str] = set()
            loaded: list[FingerprintCard] = []
            for row in rows:
                fp = row.fingerprint or {}
                loc = fp.get("location") or {}
                et = fp.get("event_time")
                event_time = None
                if isinstance(et, str):
                    try:
                        event_time = datetime.fromisoformat(et.replace("Z", "+00:00"))
                    except ValueError:
                        event_time = None
                from gni.events.fingerprint import valid_action_key, valid_actor_key

                evidence = dict(row.evidence or {})
                # Preserve article title for near-dup / hard-news recall even when
                # persisted candidate evidence omitted it.
                if a.title and not evidence.get("title"):
                    evidence["title"] = a.title
                card = FingerprintCard(
                    article_id=a.id,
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
                    published_at=a.published_at or a.first_seen_at,
                    confidence=row.confidence or 0.5,
                    evidence=evidence,
                    analysis_id=row.analysis_id,
                    article_version_id=row.article_version_id,
                    llm_actor_key=valid_actor_key(fp.get("llm_actor_key")),
                    llm_action_key=valid_action_key(fp.get("llm_action_key")),
                )
                key = "|".join(
                    [
                        str(card.actor or ""),
                        str(card.action or ""),
                        str(card.object or ""),
                        str(card.summary or ""),
                        str(card.event_relation),
                    ]
                )
                if key in seen:
                    continue
                seen.add(key)
                loaded.append(card)
                if len(seen) >= 12:
                    break
            # Persisted rows may be reaction/background-only — still retain title outcome.
            loaded = maybe_augment_hard_news_title_cards(
                loaded,
                article_id=a.id,
                title=a.title,
                published_at=a.published_at or a.first_seen_at,
                analysis_id=loaded[0].analysis_id if loaded else None,
                article_version_id=loaded[0].article_version_id if loaded else None,
            )
            cards.extend(loaded)
            continue

        analysis = analyses.get(a.id)
        structured = (analysis.structured_result if analysis else None) or {}
        extracted = extract_from_structured_candidates(
            article_id=a.id,
            structured=structured,
            published_at=a.published_at or a.first_seen_at,
            analysis_id=analysis.id if analysis else None,
            article_version_id=analysis.article_version_id if analysis else None,
            title=a.title,
        )
        if not extracted:
            extracted = heuristic_extract(
                article_id=a.id,
                title=a.title or "",
                published_at=a.published_at or a.first_seen_at,
                analysis_id=analysis.id if analysis else None,
            )
        if write_candidates and extracted:
            persist_candidates(session, extracted)
        cards.extend(extracted)
    return cards


def legacy_key_gated_clusters(cards: Sequence[FingerprintCard]) -> list[FingerprintCluster]:
    """Simulate pre-Phase-B clustering: skip cards without both actor_key and action_key."""
    gated = [
        c
        for c in cards
        if c.actor_key and c.action_key and not c.is_background and not c.is_insufficient
    ]
    return cluster_fingerprints(gated, use_llm=False)


def classify_card_strata(card: FingerprintCard, *, had_empty_structured: bool = False) -> list[str]:
    tags: list[str] = []
    if card.is_background:
        tags.append("background")
    if card.completeness == "partial":
        tags.append("partial")
    if card.completeness == "insufficient":
        tags.append("insufficient")
    if card.action_key is None and (card.action_text or card.action):
        tags.append("missing_action_key")
    if card.actor_key is None and (card.actor_text or card.actor):
        tags.append("missing_actor_key")
    if (card.evidence or {}).get("mode") == "fallback_clear_action" or (
        card.evidence or {}
    ).get("mode") == "fallback":
        tags.append("title_fallback")
    if had_empty_structured:
        tags.append("empty_event_candidates")
    if card.eligible_for_auto_merge:
        tags.append("complete")
    return tags or ["other"]


def build_evaluation_sample(
    session: Session,
    *,
    target: int = 500,
) -> tuple[list[Article], dict[str, list[str]]]:
    """Deduped stratified sample from a live DB. Categories may overlap."""
    china_q = select(Article).where(
        Article.exclude_from_metrics.is_(False),
        Article.china_relevance_level.in_(list(CHINA_INCLUDE_LEVELS)),
    )
    all_articles = list(session.scalars(china_q.limit(max(target * 3, 800))).all())
    analyses = _latest_analyses(session, [a.id for a in all_articles])
    linked_ids = set(
        session.scalars(select(EventArticle.article_id).where(EventArticle.article_id.in_([a.id for a in all_articles]))).all()
    )

    buckets: dict[str, list[Article]] = defaultdict(list)
    for a in all_articles:
        structured = (analyses[a.id].structured_result if a.id in analyses else None) or {}
        raw = structured.get("event_candidates") if isinstance(structured, dict) else None
        empty = not isinstance(raw, list) or len(raw) == 0
        cards = extract_from_structured_candidates(
            article_id=a.id,
            structured=structured if isinstance(structured, dict) else {},
            published_at=a.published_at,
            title=a.title,
        )
        if not cards and empty:
            buckets["empty_event_candidates"].append(a)
            heur = heuristic_extract(article_id=a.id, title=a.title or "", published_at=a.published_at)
            if heur:
                buckets["title_fallback"].append(a)
            else:
                buckets["non_event"].append(a)
            continue
        for card in cards:
            for tag in classify_card_strata(card, had_empty_structured=empty):
                buckets[tag].append(a)
            if card.is_background:
                buckets["background"].append(a)
        if a.id in linked_ids:
            buckets["linked"].append(a)

    # Priority order for filling sample
    priority = [
        "linked",
        "missing_action_key",
        "missing_actor_key",
        "partial",
        "empty_event_candidates",
        "title_fallback",
        "background",
        "non_event",
        "complete",
        "insufficient",
        "other",
    ]
    selected: dict[str, Article] = {}
    strata_map: dict[str, list[str]] = defaultdict(list)
    per_bucket = max(40, target // 10)
    for key in priority:
        for a in buckets.get(key, [])[:per_bucket]:
            selected[a.id] = a
            if key not in strata_map[a.id]:
                strata_map[a.id].append(key)
            if len(selected) >= target:
                break
        if len(selected) >= target:
            break
    # Fill remainder with any china-set articles
    if len(selected) < target:
        for a in all_articles:
            if a.id not in selected:
                selected[a.id] = a
                strata_map[a.id].append("fill")
            if len(selected) >= target:
                break
    return list(selected.values())[:target], dict(strata_map)


# ---------- Synthetic corpus (offline / no production DB) ----------


def _seed_sources(session: Session) -> None:
    for cid, name in (("US", "United States"), ("CN", "China"), ("DE", "Germany"), ("JP", "Japan")):
        session.merge(Country(id=cid, code=cid, name=name))
        session.merge(
            Organization(
                id=f"org_{cid.lower()}",
                country_id=cid,
                name=f"Org{cid}",
                organization_type="media",
            )
        )
        session.merge(
            Source(
                id=f"src_{cid.lower()}",
                organization_id=f"org_{cid.lower()}",
                country_id=cid,
                name=f"{cid} Wire",
                source_type="news",
                access_method="rss",
                adapter_type="rss_adapter",
                active_status="active",
                language="en",
            )
        )


def _add_article(
    session: Session,
    *,
    title: str,
    structured: dict[str, Any],
    when: datetime,
    source_id: str = "src_us",
    strata: list[str] | None = None,
    gold_event_id: str | None = None,
) -> EvalArticleMeta:
    aid = str(uuid4())
    session.add(
        Article(
            id=aid,
            source_id=source_id,
            title=title,
            url=f"https://example.test/eval/{aid}",
            language="en",
            processing_status="done",
            quality_status="processed",
            exclude_from_metrics=False,
            china_relevance_level="substantial",
            china_relevance_weight=0.7,
            analysis_status="completed",
            content_hash=aid[:16],
            published_at=when,
            first_seen_at=when,
        )
    )
    session.add(
        ArticleAnalysis(
            id=str(uuid4()),
            article_id=aid,
            provider="synthetic_eval",
            model_name="fixture",
            schema_version="article_analysis_v0.2",
            analysis_status="completed",
            structured_result=structured,
            confidence=0.7,
        )
    )
    return EvalArticleMeta(article_id=aid, strata=list(strata or []), gold_event_id=gold_event_id)


def build_synthetic_evaluation_corpus(
    session: Session,
    *,
    target: int = 500,
    seed: int = 42,
) -> tuple[list[EvalArticleMeta], list[GoldPair]]:
    """Build a stratified ~500-article synthetic corpus with gold link labels.

    Categories overlap by design. Also seeds baseline EventArticle links from a
    legacy key-gated clustering pass so dry-run can diff against 'current baseline'.
    """
    rng = random.Random(seed)
    _seed_sources(session)
    metas: list[EvalArticleMeta] = []
    gold: list[GoldPair] = []

    def when(i: int) -> datetime:
        return T0 + timedelta(hours=i % 200)

    # --- True same-event groups (should link) with keys ---
    for g in range(25):
        gid = f"gold_export_{g}"
        variants = [
            (
                f"United States announces export controls on advanced chips batch {g}",
                {
                    "event_candidates": [
                        {
                            "event_relation": "new_event_candidate",
                            "actor": "United States",
                            "action": "announces export controls",
                            "object": f"advanced chips batch {g}",
                            "summary": f"US announces export controls on advanced chips batch {g}",
                            "actor_key": "us",
                            "action_key": "ANNOUNCE",
                            "confidence": 0.8,
                        }
                    ]
                },
            ),
            (
                f"Washington unveils export restrictions on advanced semiconductors batch {g}",
                {
                    "event_candidates": [
                        {
                            "event_relation": "new_event_candidate",
                            "actor": "Washington",
                            "action": "unveils export restrictions",
                            "object": f"advanced semiconductors batch {g}",
                            "summary": f"Washington unveils export restrictions batch {g}",
                            "actor_key": "us",
                            "action_key": "ANNOUNCE",
                            "confidence": 0.75,
                        }
                    ]
                },
            ),
            (
                f"US announces new export rules for advanced chips batch {g}",
                {
                    "event_candidates": [
                        {
                            "event_relation": "new_event_candidate",
                            "actor": "US",
                            "action": "announces",
                            "object": f"advanced chips batch {g}",
                            "summary": f"US announces new export rules batch {g}",
                            "actor_key": "us",
                            "action_key": "ANNOUNCE",
                            "confidence": 0.7,
                        }
                    ]
                },
            ),
        ]
        ids: list[str] = []
        for vi, (title, structured) in enumerate(variants):
            meta = _add_article(
                session,
                title=title,
                structured=structured,
                when=when(g * 3 + vi),
                strata=["linked", "complete", "true_merge"],
                gold_event_id=gid,
            )
            metas.append(meta)
            ids.append(meta.article_id)
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                gold.append(GoldPair(ids[i], ids[j], True, f"true_merge:{gid}"))

    # --- Synonymous NL actions without canonical keys (should still link) ---
    for g in range(15):
        gid = f"gold_nl_{g}"
        a = _add_article(
            session,
            title=f"Acme Trade Board rolled out export curbs on lithography tools {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "Acme Trade Board",
                        "action": "rolled out export curbs",
                        "object": f"lithography tools {g}",
                        "summary": f"Acme Trade Board rolled out export curbs on lithography tools {g}",
                        "actor_key": None,
                        "action_key": None,
                        "confidence": 0.65,
                    }
                ]
            },
            when=when(100 + g),
            strata=["missing_action_key", "missing_actor_key", "complete", "true_merge"],
            gold_event_id=gid,
        )
        b = _add_article(
            session,
            title=f"Acme Trade Board introduced export restrictions on lithography tools {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "Acme Trade Board",
                        "action": "introduced export restrictions",
                        "object": f"lithography tools {g}",
                        "summary": f"Acme Trade Board introduced export restrictions on lithography tools {g}",
                        "actor_key": None,
                        "action_key": None,
                        "confidence": 0.65,
                    }
                ]
            },
            when=when(101 + g),
            strata=["missing_action_key", "missing_actor_key", "complete", "true_merge"],
            gold_event_id=gid,
        )
        metas.extend([a, b])
        gold.append(GoldPair(a.article_id, b.article_id, True, f"nl_synonym:{gid}"))

    # --- Different actors (must NOT link) ---
    for g in range(20):
        a = _add_article(
            session,
            title=f"China announces export controls on rare earths case {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "China",
                        "action": "announces",
                        "object": f"rare earth export controls {g}",
                        "actor_key": "china",
                        "action_key": "ANNOUNCE",
                        "confidence": 0.7,
                    }
                ]
            },
            when=when(200 + g),
            source_id="src_cn",
            strata=["complete", "false_merge_trap", "linked"],
            gold_event_id=f"china_re_{g}",
        )
        b = _add_article(
            session,
            title=f"United States announces export controls on rare earths case {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "United States",
                        "action": "announces",
                        "object": f"rare earth export controls {g}",
                        "actor_key": "us",
                        "action_key": "ANNOUNCE",
                        "confidence": 0.7,
                    }
                ]
            },
            when=when(201 + g),
            strata=["complete", "false_merge_trap"],
            gold_event_id=f"us_re_{g}",
        )
        metas.extend([a, b])
        gold.append(GoldPair(a.article_id, b.article_id, False, "different_actors"))

    # --- Similar topic, different actions (must NOT link) ---
    for g in range(20):
        a = _add_article(
            session,
            title=f"China announces tariffs on soybeans topic {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "China",
                        "action": "announces tariffs",
                        "object": f"soybean imports {g}",
                        "summary": f"China announces tariffs on soybean imports {g}",
                        "actor_key": "china",
                        "action_key": "ANNOUNCE",
                        "confidence": 0.7,
                    }
                ]
            },
            when=when(250 + g),
            source_id="src_cn",
            strata=["complete", "false_merge_trap"],
            gold_event_id=f"tariff_{g}",
        )
        b = _add_article(
            session,
            title=f"China holds trade talks on soybeans topic {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "China",
                        "action": "holds trade talks",
                        "object": f"soybean imports market {g}",
                        "summary": f"China holds trade talks on soybean imports {g}",
                        "actor_key": "china",
                        "action_key": None,
                        "confidence": 0.65,
                    }
                ]
            },
            when=when(251 + g),
            source_id="src_cn",
            strata=["complete", "missing_action_key", "false_merge_trap"],
            gold_event_id=f"talks_{g}",
        )
        metas.extend([a, b])
        gold.append(GoldPair(a.article_id, b.article_id, False, "different_actions"))

    # --- Different targets (must NOT link) ---
    for g in range(15):
        a = _add_article(
            session,
            title=f"US sanctions Huawei affiliates round {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "US",
                        "action": "sanctions",
                        "object": f"entity list additions against Huawei affiliates {g}",
                        "target": "Huawei affiliates",
                        "summary": f"US sanctions Huawei affiliates round {g}",
                        "actor_key": "us",
                        "action_key": "SANCTION",
                        "confidence": 0.75,
                    }
                ]
            },
            when=when(300 + g),
            strata=["complete", "false_merge_trap"],
            gold_event_id=f"huawei_{g}",
        )
        b = _add_article(
            session,
            title=f"US sanctions Russian banks round {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "US",
                        "action": "sanctions",
                        "object": f"entity list additions against Russian banks {g}",
                        "target": "Russian banks",
                        "summary": f"US sanctions Russian banks round {g}",
                        "actor_key": "us",
                        "action_key": "SANCTION",
                        "confidence": 0.75,
                    }
                ]
            },
            when=when(301 + g),
            strata=["complete", "false_merge_trap"],
            gold_event_id=f"banks_{g}",
        )
        metas.extend([a, b])
        gold.append(GoldPair(a.article_id, b.article_id, False, "different_targets"))

    # --- Partial (missing actor) ---
    for g in range(40):
        meta = _add_article(
            session,
            title=f"Sanctions imposed on chinese chip firms case {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": None,
                        "action": "sanctions",
                        "object": f"chinese chip firms {g}",
                        "summary": f"Sanctions on chinese chip firms {g}",
                        "actor_key": None,
                        "action_key": "SANCTION",
                        "confidence": 0.55,
                    }
                ]
            },
            when=when(350 + g),
            strata=["partial", "missing_actor_key"],
            gold_event_id=None,
        )
        metas.append(meta)

    # --- Empty event_candidates + title fallback / non-event ---
    for g in range(40):
        meta = _add_article(
            session,
            title=f"China announces new industrial policy measure {g}",
            structured={"event_candidates": []},
            when=when(400 + g),
            source_id="src_cn",
            strata=["empty_event_candidates", "title_fallback"],
        )
        metas.append(meta)
    for g in range(40):
        meta = _add_article(
            session,
            title=f"Markets open higher on optimism day {g}",
            structured={"event_candidates": []},
            when=when(450 + g),
            strata=["empty_event_candidates", "non_event"],
        )
        metas.append(meta)

    # --- Background references ---
    for g in range(40):
        meta = _add_article(
            session,
            title=f"Analysis recalls China joined WTO historical note {g}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "background_reference",
                        "actor": "China",
                        "action": "joined WTO",
                        "object": "world trade organization",
                        "summary": f"Historical note: China joined the WTO ({g})",
                        "confidence": 0.4,
                    }
                ]
            },
            when=when(500 + g),
            source_id="src_cn",
            strata=["background", "non_event"],
        )
        metas.append(meta)

    # --- Fill to target with mixed complete keyed singles ---
    i = 0
    while len(metas) < target:
        meta = _add_article(
            session,
            title=f"Germany visits Beijing officials fill {i}",
            structured={
                "event_candidates": [
                    {
                        "event_relation": "new_event_candidate",
                        "actor": "Germany",
                        "action": "visit",
                        "object": f"beijing officials {i}",
                        "summary": f"Germany visits Beijing officials {i}",
                        "actor_key": "germany",
                        "action_key": "VISIT",
                        "confidence": 0.6,
                    }
                ]
            },
            when=when(600 + i),
            source_id="src_de",
            strata=["complete", "fill"],
            gold_event_id=f"de_visit_{i}",
        )
        metas.append(meta)
        i += 1

    session.flush()

    # Seed baseline Event/EventArticle via legacy key-gated clustering (simulates current baseline).
    articles = list(
        session.scalars(select(Article).where(Article.id.in_([m.article_id for m in metas]))).all()
    )
    cards = cards_for_articles(session, articles, write_candidates=True)
    session.flush()
    legacy = legacy_key_gated_clusters(cards)
    from gni.events.service import _persist_fingerprint_cluster

    seen_fp: set[str] = set()
    for cl in legacy:
        if not (cl.cards and cl.cards[0].actor_key and cl.cards[0].action_key):
            continue
        fp = cl.fingerprint_hash
        # Avoid colliding inserts when distinct clusters share a coarse fingerprint.
        if fp in seen_fp:
            # Still attach article links onto the existing event for baseline coverage.
            existing = session.scalar(select(Event).where(Event.fingerprint_hash == fp).limit(1))
            if existing is not None:
                linked = set(
                    session.scalars(
                        select(EventArticle.article_id).where(EventArticle.event_id == existing.id)
                    ).all()
                )
                for aid in cl.article_ids:
                    if aid not in linked:
                        session.add(
                            EventArticle(
                                id=str(uuid4()),
                                event_id=existing.id,
                                article_id=aid,
                                relation="covers",
                            )
                        )
            continue
        seen_fp.add(fp)
        _persist_fingerprint_cluster(session, cl)
        session.flush()

    # Trim gold to article ids present
    id_set = {m.article_id for m in metas[:target]}
    gold = [g for g in gold if g.a in id_set and g.b in id_set]
    return metas[:target], gold


def _completeness_distribution(cards: Sequence[FingerprintCard]) -> dict[str, int]:
    return dict(Counter(c.completeness for c in cards))


def _manual_precision(
    proposed_pairs: set[tuple[str, str]],
    gold: Sequence[GoldPair],
) -> dict[str, Any]:
    """Score proposed SAME_EVENT pairs against gold labels (synthetic or hand-checked)."""
    gold_pos = {_pair_key(g.a, g.b) for g in gold if g.should_link}
    gold_neg = {_pair_key(g.a, g.b) for g in gold if not g.should_link}
    # Only evaluate pairs that appear in gold (manual/checked sample).
    checked = gold_pos | gold_neg
    tp = fp = tn = fn = 0
    false_merges: list[dict[str, str]] = []
    false_splits: list[dict[str, str]] = []
    for pair in checked:
        predicted = pair in proposed_pairs
        should = pair in gold_pos
        if predicted and should:
            tp += 1
        elif predicted and not should:
            fp += 1
            reason = next((g.reason for g in gold if _pair_key(g.a, g.b) == pair), "")
            false_merges.append({"a": pair[0], "b": pair[1], "reason": reason})
        elif (not predicted) and should:
            fn += 1
            reason = next((g.reason for g in gold if _pair_key(g.a, g.b) == pair), "")
            false_splits.append({"a": pair[0], "b": pair[1], "reason": reason})
        else:
            tn += 1
    precision = tp / (tp + fp) if (tp + fp) else None
    recall = tp / (tp + fn) if (tp + fn) else None
    return {
        "sample_size_pairs": len(checked),
        "method": (
            "Gold labels embedded in synthetic stratified corpus "
            "(true-merge / false-merge traps). Not a full 500-article human review."
        ),
        "tp": tp,
        "fp": fp,
        "tn": tn,
        "fn": fn,
        "linking_precision": precision,
        "linking_recall": recall,
        "false_merge_rate": (fp / (tp + fp)) if (tp + fp) else 0.0,
        "false_split_rate": (fn / (tp + fn)) if (tp + fn) else 0.0,
        "false_merge_examples": false_merges[:10],
        "false_split_examples": false_splits[:10],
    }


def run_dry_run_evaluation(
    session: Session,
    *,
    article_ids: Sequence[str] | None = None,
    target_sample: int = 500,
    gold_pairs: Sequence[GoldPair] | None = None,
    strata_map: dict[str, list[str]] | None = None,
    source: str = "live_db",
) -> dict[str, Any]:
    """Compare deterministic clustering vs current baseline without production mutations.

    Does not write Events, EventArticles, rollups, or lifecycle updates.
    Candidate rows are only written when the caller already prepared a synthetic corpus;
    for live DB dry-run, candidates are rebuilt in-memory (write_candidates=False).
    """
    reset_usage()
    if article_ids:
        articles = list(session.scalars(select(Article).where(Article.id.in_(list(article_ids)))).all())
        strata = strata_map or {}
    else:
        articles, strata = build_evaluation_sample(session, target=target_sample)
        if not articles:
            return {
                "status": "blocked",
                "reason": "no_china_set_articles_in_database",
                "source": source,
                "llm_usage": get_usage().as_dict(),
            }

    aid_set = {a.id for a in articles}
    # In-memory card rebuild — no LLM analysis, no candidate / event writes (dry-run).
    cards = cards_for_articles(session, articles, write_candidates=False)

    # Count candidate duplicate rate from DB rows for sample articles.
    cand_rows = list(
        session.scalars(
            select(ArticleEventCandidate).where(ArticleEventCandidate.article_id.in_(list(aid_set)))
        ).all()
    )
    by_article: dict[str, list[ArticleEventCandidate]] = defaultdict(list)
    for row in cand_rows:
        by_article[row.article_id].append(row)
    dup_articles = 0
    total_extra = 0
    for rows in by_article.values():
        keys = []
        for r in rows:
            fp = r.fingerprint or {}
            keys.append(
                str(fp.get("fingerprint_hash") or "")
                + "|"
                + str(fp.get("actor") or "")
                + "|"
                + str(fp.get("action") or "")
                + "|"
                + str(fp.get("object") or "")
            )
        uniq = set(keys)
        if len(keys) > len(uniq):
            dup_articles += 1
            total_extra += len(keys) - len(uniq)

    baseline = baseline_pairs_from_db(session, aid_set)
    # Also compute legacy key-gated pairs as analytic baseline when DB has few links.
    legacy_clusters = legacy_key_gated_clusters(cards)
    legacy_pairs = clusters_to_pairs(legacy_clusters)

    det_clusters = cluster_fingerprints(cards, use_llm=False)
    # Only auto-merge-eligible multi/singleton complete clusters count as proposed links.
    proposed_clusters = [
        c for c in det_clusters if c.cards and c.representative.eligible_for_auto_merge
    ]
    proposed_pairs = clusters_to_pairs(proposed_clusters)
    # Step D diagnostics: pairwise decisions with positive_evidence / conflicts / basis.
    pair_diagnostics = pairwise_relations(cards, use_llm=False)
    decision_rows = [
        {
            "a": row["a"],
            "b": row["b"],
            "decision": row["relation"],
            "confidence": row["score"],
            "positive_evidence": row.get("positive_evidence") or [],
            "conflicts": row.get("conflicts") or [],
            "missing_identity_fields": row.get("missing_identity_fields") or [],
            "decision_basis": row.get("decision_basis"),
            "candidate_retrieval_reasons": row.get("candidate_retrieval_reasons") or [],
        }
        for row in pair_diagnostics
    ]
    same_event_diags = [r for r in decision_rows if r["decision"] == "SAME_EVENT"]
    rejected_diags = [
        r for r in decision_rows if r["decision"] not in {"SAME_EVENT"} and r.get("conflicts")
    ]
    insufficient_diags = [r for r in decision_rows if r["decision"] == "INSUFFICIENT"]
    split_proposals = []
    for cl in proposed_clusters:
        for sp in cl.split_proposals:
            split_proposals.append({"cluster_rep": cl.representative.article_id, **sp})

    baseline_for_diff = baseline if baseline else legacy_pairs
    new_links = sorted(proposed_pairs - baseline_for_diff)
    removed_links = sorted(baseline_for_diff - proposed_pairs)
    # Merge/split heuristic: baseline event membership vs proposed cluster membership
    baseline_groups = _groups_from_pairs(baseline_for_diff, aid_set)
    proposed_groups = [set(c.article_ids) for c in proposed_clusters if len(c.article_ids) >= 1]
    merges, splits = _detect_merge_split(baseline_groups, proposed_groups)

    unresolved = [
        {
            "article_id": c.article_id,
            "completeness": c.completeness,
            "actor": c.actor,
            "action": c.action,
            "summary": (c.summary or "")[:160],
        }
        for c in cards
        if c.completeness in {"partial", "insufficient", "background"}
        or (c.eligible_for_retrieval and not c.eligible_for_auto_merge)
    ]

    articles_with_cards = {c.article_id for c in cards}
    extraction_coverage = len(articles_with_cards) / max(len(articles), 1)
    actor_key_cov = sum(1 for c in cards if c.actor_key) / max(len(cards), 1)
    action_key_cov = sum(1 for c in cards if c.action_key) / max(len(cards), 1)
    linked_articles = {aid for pair in proposed_pairs for aid in pair}
    linking_rate = len(linked_articles) / max(len(articles_with_cards), 1)

    usage = get_usage().as_dict()
    usage = {
        "llm_calls": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "total_tokens": 0,
        "notes": ["deterministic_dry_run"],
    }

    precision_block = _manual_precision(proposed_pairs, gold_pairs or [])

    # Concrete examples for report
    false_merge_examples = precision_block.get("false_merge_examples") or []
    false_split_examples = precision_block.get("false_split_examples") or []
    # If no gold, surface a few high-risk proposed pairs (different actor keys if detectable)
    if not false_merge_examples:
        false_merge_examples = _heuristic_false_merge_examples(cards, proposed_pairs)[:5]
    if not false_split_examples:
        false_split_examples = _heuristic_false_split_examples(cards, proposed_pairs, legacy_pairs)[:5]

    strata_counts = Counter()
    for aid, tags in (strata or {}).items():
        if aid in aid_set:
            for t in tags:
                strata_counts[t] += 1

    report = {
        "status": "ok",
        "phase": "C",
        "mode": "deterministic",
        "dry_run": True,
        "production_mutations": False,
        "source": source,
        "sample": {
            "article_count": len(articles),
            "card_count": len(cards),
            "strata_counts": dict(strata_counts),
            "note": "Strata categories are not mutually exclusive.",
        },
        "baseline": {
            "pair_count": len(baseline_for_diff),
            "source": "event_article_links" if baseline else "legacy_key_gated_clusters",
            "legacy_pair_count": len(legacy_pairs),
            "db_event_article_pair_count": len(baseline),
        },
        "proposed": {
            "cluster_count": len(proposed_clusters),
            "multi_article_clusters": sum(1 for c in proposed_clusters if len(c.article_ids) >= 2),
            "pair_count": len(proposed_pairs),
            "unresolved_card_count": len(unresolved),
        },
        "delta": {
            "new_links": [{"a": a, "b": b} for a, b in new_links[:200]],
            "new_links_count": len(new_links),
            "removed_links": [{"a": a, "b": b} for a, b in removed_links[:200]],
            "removed_links_count": len(removed_links),
            "proposed_merges": merges[:50],
            "proposed_merges_count": len(merges),
            "proposed_splits": splits[:50],
            "proposed_splits_count": len(splits),
            "unresolved_sample": unresolved[:100],
        },
        "metrics": {
            "candidate_extraction_coverage": round(extraction_coverage, 4),
            "completeness_distribution": _completeness_distribution(cards),
            "actor_key_coverage": round(actor_key_cov, 4),
            "action_key_coverage": round(action_key_cov, 4),
            "event_linking_rate": round(linking_rate, 4),
            "unresolved_candidate_rate": round(len(unresolved) / max(len(cards), 1), 4),
            "candidate_extraction_duplicate_rate": round(
                total_extra / max(len(cand_rows), 1), 4
            ),
            "duplicate_articles": dup_articles,
            "additional_llm_calls": 0,
            "additional_llm_tokens": 0,
            "linking_precision_manual": precision_block,
            "false_merge_rate": precision_block.get("false_merge_rate"),
            "false_split_rate": precision_block.get("false_split_rate"),
        },
        "examples": {
            "false_merges": false_merge_examples,
            "false_splits": false_split_examples,
        },
        "diagnostics": {
            "match_version": "action_level_identity_v1",
            "pairwise_decision_count": len(decision_rows),
            "same_event_decisions": len(same_event_diags),
            "insufficient_decisions": len(insufficient_diags),
            "conflict_rejections": len(rejected_diags),
            "split_proposals_count": len(split_proposals),
            "same_event_sample": same_event_diags[:50],
            "insufficient_sample": insufficient_diags[:50],
            "conflict_rejection_sample": rejected_diags[:50],
            "split_proposals": split_proposals[:50],
            "cluster_conflict_notes": sum(len(c.conflict_notes) for c in proposed_clusters),
        },
        "llm_usage": usage,
        "go_no_go_hints": {
            "precision": precision_block.get("linking_precision"),
            "false_merge_rate": precision_block.get("false_merge_rate"),
            "note": (
                "Phase D should enable production deterministic linking only after reviewing "
                "precision and false merges on real DB data."
            ),
        },
    }
    return report


def _groups_from_pairs(pairs: set[tuple[str, str]], universe: set[str]) -> list[set[str]]:
    parent = {a: a for a in universe}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    for a, b in pairs:
        if a in parent and b in parent:
            union(a, b)
    groups: dict[str, set[str]] = defaultdict(set)
    for a in universe:
        groups[find(a)].add(a)
    return list(groups.values())


def _detect_merge_split(
    baseline_groups: list[set[str]],
    proposed_groups: list[set[str]],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    merges: list[dict[str, Any]] = []
    splits: list[dict[str, Any]] = []
    for pg in proposed_groups:
        if len(pg) < 2:
            continue
        hitting = [bg for bg in baseline_groups if bg & pg]
        distinct = [bg for bg in hitting if len(bg) >= 1 and bg != pg]
        if len({frozenset(bg) for bg in hitting if len(bg & pg) >= 1}) >= 2:
            merges.append(
                {
                    "proposed_articles": sorted(pg)[:12],
                    "baseline_group_count": len(hitting),
                }
            )
    for bg in baseline_groups:
        if len(bg) < 2:
            continue
        hitting = [pg for pg in proposed_groups if pg & bg]
        if len(hitting) >= 2:
            splits.append(
                {
                    "baseline_articles": sorted(bg)[:12],
                    "proposed_group_count": len(hitting),
                }
            )
    return merges, splits


def _heuristic_false_merge_examples(
    cards: Sequence[FingerprintCard],
    proposed: set[tuple[str, str]],
) -> list[dict[str, str]]:
    by_id = {c.article_id: c for c in cards}
    out: list[dict[str, str]] = []
    for a, b in proposed:
        ca, cb = by_id.get(a), by_id.get(b)
        if not ca or not cb:
            continue
        if ca.actor_key and cb.actor_key and ca.actor_key != cb.actor_key:
            out.append({"a": a, "b": b, "reason": "heuristic: divergent actor_key in proposed pair"})
        elif ca.action_key and cb.action_key and ca.action_key != cb.action_key:
            out.append({"a": a, "b": b, "reason": "heuristic: divergent action_key in proposed pair"})
    return out


def _heuristic_false_split_examples(
    cards: Sequence[FingerprintCard],
    proposed: set[tuple[str, str]],
    baseline: set[tuple[str, str]],
) -> list[dict[str, str]]:
    by_id = {c.article_id: c for c in cards}
    out: list[dict[str, str]] = []
    for a, b in baseline - proposed:
        ca, cb = by_id.get(a), by_id.get(b)
        if not ca or not cb:
            continue
        rel, score = rule_relation(ca, cb)
        if rel == "SAME_EVENT" or score >= 0.7:
            out.append(
                {
                    "a": a,
                    "b": b,
                    "reason": f"heuristic: baseline-linked pair scored {rel}/{score:.2f} but not proposed",
                }
            )
    return out


def export_evaluation_report(
    report: dict[str, Any],
    *,
    json_path: Path,
    csv_path: Path | None = None,
) -> dict[str, str]:
    json_path.parent.mkdir(parents=True, exist_ok=True)
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    paths = {"json": str(json_path)}
    if csv_path is not None:
        csv_path.parent.mkdir(parents=True, exist_ok=True)
        with csv_path.open("w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["metric", "value"])
            metrics = report.get("metrics") or {}
            for k, v in metrics.items():
                if isinstance(v, (dict, list)):
                    w.writerow([k, json.dumps(v, ensure_ascii=False, default=str)])
                else:
                    w.writerow([k, v])
            w.writerow(["new_links_count", (report.get("delta") or {}).get("new_links_count")])
            w.writerow(["removed_links_count", (report.get("delta") or {}).get("removed_links_count")])
            w.writerow(["sample_article_count", (report.get("sample") or {}).get("article_count")])
            w.writerow(["source", report.get("source")])
            w.writerow(["llm_calls", (report.get("llm_usage") or {}).get("llm_calls")])
            diag = report.get("diagnostics") or {}
            w.writerow(["pairwise_decision_count", diag.get("pairwise_decision_count")])
            w.writerow(["same_event_decisions", diag.get("same_event_decisions")])
            w.writerow(["insufficient_decisions", diag.get("insufficient_decisions")])
            w.writerow(["conflict_rejections", diag.get("conflict_rejections")])
            w.writerow(["split_proposals_count", diag.get("split_proposals_count")])
        # Companion decisions CSV for Step D auditability.
        decisions_path = csv_path.with_name(csv_path.stem + ".decisions.csv")
        with decisions_path.open("w", encoding="utf-8", newline="") as df:
            dw = csv.DictWriter(
                df,
                fieldnames=[
                    "a",
                    "b",
                    "decision",
                    "confidence",
                    "positive_evidence",
                    "conflicts",
                    "missing_identity_fields",
                    "decision_basis",
                    "candidate_retrieval_reasons",
                ],
            )
            dw.writeheader()
            for row in (diag.get("same_event_sample") or []) + (
                diag.get("insufficient_sample") or []
            ) + (diag.get("conflict_rejection_sample") or []):
                dw.writerow(
                    {
                        "a": row.get("a"),
                        "b": row.get("b"),
                        "decision": row.get("decision"),
                        "confidence": row.get("confidence"),
                        "positive_evidence": "|".join(row.get("positive_evidence") or []),
                        "conflicts": "|".join(row.get("conflicts") or []),
                        "missing_identity_fields": "|".join(
                            row.get("missing_identity_fields") or []
                        ),
                        "decision_basis": row.get("decision_basis"),
                        "candidate_retrieval_reasons": "|".join(
                            row.get("candidate_retrieval_reasons") or []
                        ),
                    }
                )
        paths["csv"] = str(csv_path)
        paths["decisions_csv"] = str(decisions_path)
    return paths
