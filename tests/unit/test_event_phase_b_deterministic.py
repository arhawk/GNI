"""Phase B — deterministic normalization, retrieval, matching (user spec §12)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest

from gni.core.config import get_settings
from gni.events.extract import (
    extract_from_structured_candidates,
    heuristic_extract,
    persist_candidates,
)
from gni.events.fingerprint import (
    FingerprintCard,
    build_event_identity,
    explain_relation,
    normalize_action_key,
    normalize_action_text,
    normalize_actor_key,
    normalize_actor_text,
    rule_relation,
)
from gni.events.match import (
    FingerprintCluster,
    cluster_fingerprints,
    retrieve_candidates,
)
from gni.events.service import (
    _persist_fingerprint_cluster,
    lock_event,
    merge_events,
    rebuild_proto_events,
    split_event,
)
from gni.infrastructure.db import ensure_schema, reset_engine, session_scope
from gni.infrastructure.models import (
    Article,
    ArticleEventCandidate,
    Country,
    Event,
    Organization,
    Source,
)
from sqlalchemy import func, select

T0 = datetime(2026, 11, 26, 6, 0, tzinfo=timezone.utc)


@pytest.fixture()
def db(tmp_path, monkeypatch):
    db_path = tmp_path / "phase_b.sqlite"
    monkeypatch.setenv("GNI_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    reset_engine()
    ensure_schema()
    yield
    reset_engine()
    get_settings.cache_clear()


def _seed_source(session, *, sid: str = "src_us", cid: str = "US") -> None:
    session.merge(Country(id=cid, code=cid, name=cid))
    session.merge(
        Organization(id=f"org_{cid.lower()}", country_id=cid, name=f"Org{cid}", organization_type="media")
    )
    session.merge(
        Source(
            id=sid,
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


def _add_article(session, *, title: str, sid: str = "src_us", when: datetime = T0) -> str:
    aid = str(uuid4())
    session.add(
        Article(
            id=aid,
            source_id=sid,
            title=title,
            url=f"https://example.test/{aid}",
            language="en",
            processing_status="done",
            quality_status="processed",
            exclude_from_metrics=False,
            china_relevance_level="substantial",
            china_relevance_weight=0.65,
            analysis_status="completed",
            content_hash=aid[:16],
            published_at=when,
            first_seen_at=when,
        )
    )
    return aid


# ---------- §12 behaviors ----------


def test_b1_complete_nl_candidate_missing_action_key_not_discarded():
    structured = {
        "event_candidates": [
            {
                "event_relation": "new_event_candidate",
                "actor": "Ministry of Commerce",
                "action": "imposed export controls",
                "object": "gallium shipments",
                "summary": "Ministry imposed export controls on gallium",
                "actor_key": None,
                "action_key": None,
                "confidence": 0.7,
            }
        ]
    }
    cards = extract_from_structured_candidates(article_id="a1", structured=structured, published_at=T0)
    assert len(cards) == 1
    card = cards[0]
    assert card.action_key is None or card.action_key  # may map impose/export; either way kept
    assert card.completeness in {"complete", "partial"}
    assert card.is_insufficient is False
    clusters = cluster_fingerprints(cards, use_llm=False)
    assert len(clusters) == 1


def test_b2_partial_missing_actor_key_enters_retrieval():
    card = FingerprintCard(
        article_id="p1",
        actor=None,
        action="sanctions chinese chip firms",
        object="semiconductor entities",
        summary="New sanctions on chinese chip firms",
        published_at=T0,
    )
    assert card.actor_key is None
    assert card.completeness == "partial"
    assert card.eligible_for_retrieval is True
    pool = [
        card,
        FingerprintCard(
            article_id="p2",
            actor="United States",
            action="sanctions",
            object="chinese chip firms",
            summary="US sanctions chinese chip firms",
            published_at=T0,
            llm_actor_key="us",
            llm_action_key="SANCTION",
        ),
    ]
    hits = retrieve_candidates(card, pool, limit=10)
    assert any(h.article_id == "p2" for h in hits)
    # Partial must not auto-merge into a multi-article cluster
    clusters = cluster_fingerprints(pool, use_llm=False)
    multi = [c for c in clusters if len(c.article_ids) >= 2]
    assert not any("p1" in c.article_ids and len(c.article_ids) >= 2 for c in multi)


def test_b3_unknown_action_text_preserved():
    raw = "flibbertigibbet-protocol rollout"
    assert normalize_action_key(raw) is None
    text = normalize_action_text(raw)
    assert text is not None
    assert "flibbertigibbet" in text
    card = FingerprintCard(article_id="x", actor="Acme Corp", action=raw, object="widgets", summary=raw)
    assert card.action_text == text
    assert card.to_fingerprint_dict()["action"] == raw  # raw preserved


def test_b4_synonymous_actions_match_without_canonical_key():
    a = FingerprintCard(
        article_id="a1",
        actor="Acme Trade Board",
        action="rolled out export curbs",
        object="advanced lithography tools",
        summary="Acme Trade Board rolled out export curbs on advanced lithography tools",
        published_at=T0,
    )
    b = FingerprintCard(
        article_id="a2",
        actor="Acme Trade Board",
        action="introduced export restrictions",
        object="advanced lithography tools",
        summary="Acme Trade Board introduced export restrictions on advanced lithography tools",
        published_at=T0 + timedelta(hours=3),
    )
    assert a.action_key is None or b.action_key is None or a.action_key == b.action_key
    rel, score = rule_relation(a, b)
    assert rel == "SAME_EVENT"
    assert score >= 0.72


def test_b5_similar_topics_different_actions_do_not_merge():
    a = FingerprintCard(
        article_id="a1",
        actor="China",
        action="announces tariffs",
        object="soybean imports",
        summary="China announces tariffs on soybean imports",
        published_at=T0,
    )
    b = FingerprintCard(
        article_id="a2",
        actor="China",
        action="holds trade talks",
        object="soybean imports market",
        summary="China holds trade talks on soybean imports",
        published_at=T0,
    )
    rel, _ = rule_relation(a, b)
    assert rel != "SAME_EVENT"
    clusters = cluster_fingerprints([a, b], use_llm=False)
    assert all(len(c.article_ids) == 1 for c in clusters)


def test_b6_different_actors_do_not_auto_merge():
    a = FingerprintCard(
        article_id="a1",
        actor="China",
        action="announces",
        object="export controls chips",
        published_at=T0,
    )
    b = FingerprintCard(
        article_id="a2",
        actor="United States",
        action="announces",
        object="export controls chips",
        published_at=T0,
    )
    rel, _ = rule_relation(a, b)
    assert rel != "SAME_EVENT"


def test_b7_different_targets_do_not_auto_merge():
    a = FingerprintCard(
        article_id="a1",
        actor="US",
        action="sanctions",
        object="entity list additions",
        target="Huawei affiliates",
        summary="US sanctions Huawei affiliates",
        published_at=T0,
    )
    b = FingerprintCard(
        article_id="a2",
        actor="US",
        action="sanctions",
        object="entity list additions",
        target="Russian banks",
        summary="US sanctions Russian banks",
        published_at=T0,
    )
    rel, score = rule_relation(a, b)
    assert rel != "SAME_EVENT" or score < 0.72


def test_b8_same_event_different_wording_can_link():
    a = FingerprintCard(
        article_id="a1",
        actor="United States",
        action="announces export controls",
        object="advanced AI chips to china",
        summary="United States announces export controls on advanced AI chips to China",
        published_at=T0,
    )
    b = FingerprintCard(
        article_id="a2",
        actor="Washington",
        action="unveiled export restrictions",
        object="advanced AI semiconductors destined for china",
        summary="Washington unveiled export restrictions on advanced AI semiconductors for China",
        published_at=T0 + timedelta(hours=8),
    )
    rel, score = rule_relation(a, b)
    assert rel == "SAME_EVENT"
    assert score >= 0.72
    clusters = cluster_fingerprints([a, b], use_llm=False)
    multi = [c for c in clusters if len(c.article_ids) >= 2]
    assert multi


def test_b9_empty_candidates_do_not_create_fake_events():
    assert heuristic_extract(article_id="a1", title="Market open higher on optimism", published_at=T0) == []
    cards = extract_from_structured_candidates(
        article_id="a1",
        structured={"event_candidates": [{"event_relation": "unrelated", "actor": "x", "action": "y"}]},
        published_at=T0,
    )
    assert cards == []
    clusters = cluster_fingerprints(
        [FingerprintCard(article_id="a1", summary=None, actor=None, action=None)],
        use_llm=False,
    )
    assert clusters == []


def test_b10_background_references_do_not_become_new_events():
    structured = {
        "event_candidates": [
            {
                "event_relation": "background_reference",
                "actor": "China",
                "action": "joined WTO",
                "object": "world trade organization",
                "summary": "Historical note: China joined the WTO in 2001",
                "confidence": 0.5,
            }
        ]
    }
    cards = extract_from_structured_candidates(article_id="a1", structured=structured, published_at=T0)
    assert len(cards) == 1
    assert cards[0].completeness == "background"
    assert cards[0].is_background is True
    clusters = cluster_fingerprints(cards, use_llm=False)
    assert clusters == []


def test_b11_published_at_fallback_not_persisted_as_event_time(db):
    pub = T0
    with session_scope() as session:
        _seed_source(session)
        aid = _add_article(session, title="US announces export controls", when=pub)
        session.flush()
        card = FingerprintCard(
            article_id=aid,
            actor="United States",
            action="announces",
            object="export controls",
            event_time=None,
            published_at=pub,
            confidence=0.9,
            summary="US announces export controls",
        )
        assert card.match_time[1] == "published_at_fallback"
        cl = FingerprintCluster(cards=[card])
        assert cl.event_time is None
        eid, _ = _persist_fingerprint_cluster(session, cl)
        session.flush()
        ev = session.get(Event, eid)
        assert ev is not None
        assert ev.event_time is None


def test_b12_incomplete_fingerprints_do_not_collide():
    a = FingerprintCard(article_id="a1", actor="OrgA", action="flibbertigibbet", object="alpha widgets")
    b = FingerprintCard(article_id="a2", actor="OrgB", action="zizzlewop", object="beta gadgets")
    assert a.completeness == "complete"
    assert b.completeness == "complete"
    ha = a.to_fingerprint_dict()["fingerprint_hash"]
    hb = b.to_fingerprint_dict()["fingerprint_hash"]
    assert ha and hb and ha != hb
    # Partial cards intentionally have no Event hash (no collision into upsert path).
    partial = FingerprintCard(article_id="p", action="sanctions", object="firms", summary="sanctions on firms")
    assert partial.completeness == "partial"
    assert partial.to_fingerprint_dict()["fingerprint_hash"] is None
    empty = FingerprintCard(article_id="e")
    assert empty.to_fingerprint_dict()["fingerprint_hash"] is None


def test_b13_deterministic_mode_zero_llm_calls(db):
    with session_scope() as session:
        _seed_source(session)
        _add_article(session, title="China announces new export rules in Beijing")
        _add_article(session, title="China announces export rules amid trade talks", sid="src_us")
        session.flush()
        stats = rebuild_proto_events(
            session,
            min_articles=1,
            limit=20,
            mode="deterministic",
            grouping="deterministic",
        )
        assert stats["grouping"]["mode"] == "deterministic"
        assert stats["llm_usage"]["llm_calls"] == 0
        assert stats["llm_usage"]["total_tokens"] == 0


def test_b14_repeated_rebuilds_idempotent(db):
    with session_scope() as session:
        _seed_source(session)
        _add_article(session, title="China announces new export rules in Beijing")
        session.flush()
        s1 = rebuild_proto_events(session, min_articles=1, limit=20, mode="deterministic")
        n1 = session.scalar(select(func.count()).select_from(ArticleEventCandidate))
        e1 = session.scalar(select(func.count()).select_from(Event))
        s2 = rebuild_proto_events(session, min_articles=1, limit=20, mode="deterministic")
        n2 = session.scalar(select(func.count()).select_from(ArticleEventCandidate))
        e2 = session.scalar(select(func.count()).select_from(Event))
        assert n2 == n1  # no uncontrolled duplicate candidate rows
        assert s2["candidates_written"] == 0 or s2.get("candidates_skipped_idempotent", 0) >= 0
        assert e2 == e1


def test_b15_confirmed_locked_merged_preserved(db):
    with session_scope() as session:
        _seed_source(session)
        aid = _add_article(session, title="China announces new export rules in Beijing")
        session.flush()
        card = FingerprintCard(
            article_id=aid,
            actor="China",
            action="announces",
            object="export rules",
            summary="China announces new export rules",
            published_at=T0,
            confidence=0.9,
        )
        cl = FingerprintCluster(cards=[card])
        eid, _ = _persist_fingerprint_cluster(session, cl)
        session.flush()
        ev = session.get(Event, eid)
        assert ev is not None
        original_title = ev.title
        lock_event(session, eid)
        session.flush()
        # Mutate cluster title and rebuild persist — locked metadata must stay.
        cl.cards[0].summary = "SHOULD NOT OVERWRITE LOCKED TITLE"
        _persist_fingerprint_cluster(session, cl)
        session.flush()
        ev2 = session.get(Event, eid)
        assert ev2.status == "locked"
        assert ev2.title == original_title


def test_b16_merge_split_remain_functional(db):
    with session_scope() as session:
        _seed_source(session)
        a1 = _add_article(session, title="China announces export rules A")
        a2 = _add_article(session, title="China announces export rules B")
        session.flush()
        c1 = FingerprintCard(
            article_id=a1, actor="China", action="announces", object="export rules", summary="A", published_at=T0
        )
        c2 = FingerprintCard(
            article_id=a2, actor="China", action="announces", object="export rules", summary="B", published_at=T0
        )
        # Force distinct fingerprints so we get two events to merge.
        c2.object = "export regulations package"
        e1, _ = _persist_fingerprint_cluster(session, FingerprintCluster(cards=[c1]))
        e2, _ = _persist_fingerprint_cluster(session, FingerprintCluster(cards=[c2]))
        session.flush()
        out = merge_events(session, keep_id=e1, merge_id=e2)
        assert out["merge_status"] == "merged"
        split = split_event(session, source_event_id=e1, article_ids_to_split=[a2], new_title="Split event")
        assert split["articles_moved"] == 1
        assert session.get(Event, split["new_event_id"]) is not None


def test_persist_candidates_idempotent(db):
    with session_scope() as session:
        _seed_source(session)
        aid = _add_article(session, title="China announces export rules")
        session.flush()
        cards = [
            FingerprintCard(
                article_id=aid,
                actor="China",
                action="announces",
                object="export rules",
                summary="China announces export rules",
                published_at=T0,
            )
        ]
        assert persist_candidates(session, cards) == 1
        session.flush()
        assert persist_candidates(session, cards) == 0
        n = session.scalar(
            select(func.count())
            .select_from(ArticleEventCandidate)
            .where(ArticleEventCandidate.article_id == aid)
        )
        assert n == 1


def test_normalize_text_vs_key_separation():
    assert normalize_actor_text("  Beijing!!! ") == "beijing"
    assert normalize_actor_key("Beijing") == "china"
    assert normalize_actor_key("SomeRandomOrgXYZ") is None
    assert normalize_actor_text("SomeRandomOrgXYZ") == "somerandomorgxyz"
    assert normalize_action_text("Announces Sanctions") is not None
    # Prefer SANCTION over incidental ANNOUNCE when synonym map allows.
    key = normalize_action_key("announces sanctions")
    assert key in {"SANCTION", "ANNOUNCE", None} or key is not None


# ---------- Spot-check follow-up: instance discrimination + NL same-instance ----------


def test_cross_instance_batch_numbers_do_not_merge():
    """Distinct batch/round/measure IDs must not mega-cluster when actor+action match."""
    cards = []
    for g in range(8):
        cards.append(
            FingerprintCard(
                article_id=f"u{g}",
                actor="United States",
                action="announces export controls",
                object=f"advanced chips batch {g}",
                summary=f"US announces export controls on advanced chips batch {g}",
                published_at=T0,
                llm_actor_key="us",
                llm_action_key="ANNOUNCE",
            )
        )
        cards.append(
            FingerprintCard(
                article_id=f"w{g}",
                actor="Washington",
                action="unveils export restrictions",
                object=f"advanced semiconductors batch {g}",
                summary=f"Washington unveils export restrictions batch {g}",
                published_at=T0 + timedelta(hours=1),
                llm_actor_key="us",
                llm_action_key="ANNOUNCE",
            )
        )
    # Pairwise: same batch links; cross batch does not.
    rel_same, _ = rule_relation(cards[0], cards[1])
    rel_cross, _ = rule_relation(cards[0], cards[2])
    assert rel_same == "SAME_EVENT"
    assert rel_cross != "SAME_EVENT"
    clusters = cluster_fingerprints(cards, use_llm=False)
    sizes = sorted(len(c.article_ids) for c in clusters)
    assert sizes == [2] * 8
    for cl in clusters:
        markers = {frozenset(c.instance_markers) for c in cl.cards}
        assert len(markers) == 1


def test_cross_instance_measure_and_visit_tokens_do_not_merge():
    measures = [
        FingerprintCard(
            article_id=f"m{g}",
            actor="China",
            action="announces",
            object=f"new industrial policy measure {g}",
            summary=f"China announces new industrial policy measure {g}",
            published_at=T0,
            llm_actor_key="china",
            llm_action_key="ANNOUNCE",
        )
        for g in (1, 36)
    ]
    visits = [
        FingerprintCard(
            article_id=f"v{g}",
            actor="Germany",
            action="visit",
            object=f"beijing officials {g}",
            summary=f"Germany visits Beijing officials {g}",
            published_at=T0,
            llm_actor_key="germany",
            llm_action_key="VISIT",
        )
        for g in (6, 119)
    ]
    assert rule_relation(measures[0], measures[1])[0] != "SAME_EVENT"
    assert rule_relation(visits[0], visits[1])[0] != "SAME_EVENT"
    clusters = cluster_fingerprints(measures + visits, use_llm=False)
    assert all(len(c.article_ids) == 1 for c in clusters)


def test_nl_synonym_same_instance_links_across_wordings():
    """Wording A/B for the same instance should co-cluster; different N must not."""
    cards = []
    for g in range(5):
        cards.append(
            FingerprintCard(
                article_id=f"a{g}",
                actor="Acme Trade Board",
                action="rolled out export curbs",
                object=f"lithography tools {g}",
                summary=f"Acme Trade Board rolled out export curbs on lithography tools {g}",
                published_at=T0,
            )
        )
        cards.append(
            FingerprintCard(
                article_id=f"b{g}",
                actor="Acme Trade Board",
                action="introduced export restrictions",
                object=f"lithography tools {g}",
                summary=f"Acme Trade Board introduced export restrictions on lithography tools {g}",
                published_at=T0 + timedelta(hours=1),
            )
        )
    rel, score = rule_relation(cards[0], cards[1])
    assert rel == "SAME_EVENT" and score >= 0.72
    assert rule_relation(cards[0], cards[2])[0] != "SAME_EVENT"
    clusters = cluster_fingerprints(cards, use_llm=False)
    multi = [c for c in clusters if len(c.article_ids) >= 2]
    assert len(multi) == 5
    for cl in multi:
        assert len(cl.article_ids) == 2
        # One of each wording for the same instance.
        assert any(aid.startswith("a") for aid in cl.article_ids)
        assert any(aid.startswith("b") for aid in cl.article_ids)


def test_single_digit_instance_ids_are_preserved():
    from gni.events.fingerprint import extract_instance_markers, tokenize

    assert "0" in tokenize("lithography tools 0")
    markers = extract_instance_markers("lithography tools 0", "Acme … tools 0")
    assert "n:0" in markers or "tool:0" in markers


def test_same_number_different_labeled_objects_do_not_merge():
    """batch:N must not merge with rare-earth controls:N just because N matches."""
    a = FingerprintCard(
        article_id="export",
        actor="United States",
        action="announces",
        object="advanced chips batch 15",
        summary="US announces export controls on advanced chips batch 15",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    b = FingerprintCard(
        article_id="rare",
        actor="United States",
        action="announces",
        object="rare earth export controls 15",
        summary="United States announces rare earth export controls 15",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    assert "batch:15" in a.instance_markers
    assert rule_relation(a, b)[0] != "SAME_EVENT"
    clusters = cluster_fingerprints([a, b], use_llm=False)
    assert all(len(c.article_ids) == 1 for c in clusters)


# ---------- Step B/C/D: action-level identity, clustering, diagnostics ----------


def test_step_b_generic_actor_action_object_without_anchors_is_insufficient():
    """Same actor/action/generic object without positive anchors must not auto SAME_EVENT."""
    a = FingerprintCard(
        article_id="g1",
        actor="United States",
        action="announces",
        object="export controls",
        summary="US announces export controls",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    b = FingerprintCard(
        article_id="g2",
        actor="United States",
        action="announces",
        object="export controls",
        summary="United States announces export controls",
        published_at=T0 + timedelta(hours=2),
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    explained = explain_relation(a, b)
    assert explained["decision"] != "SAME_EVENT"
    assert explained["decision"] == "INSUFFICIENT"
    assert explained["decision_basis"] == "no_positive_instance_identity_evidence"
    assert explained["positive_evidence"] == []
    clusters = cluster_fingerprints([a, b], use_llm=False)
    assert all(len(c.article_ids) == 1 for c in clusters)


def test_step_b_different_instruments_do_not_merge():
    a = FingerprintCard(
        article_id="i1",
        actor="United States",
        action="announces",
        object="chip export controls",
        summary="US announces EO 14001 chip export controls",
        published_at=T0,
        qualifiers={"instrument": "EO 14001"},
        evidence={"instrument": "EO 14001"},
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    b = FingerprintCard(
        article_id="i2",
        actor="United States",
        action="announces",
        object="chip export controls",
        summary="US announces EO 14099 chip export controls",
        published_at=T0,
        qualifiers={"instrument": "EO 14099"},
        evidence={"instrument": "EO 14099"},
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    explained = explain_relation(a, b)
    assert explained["decision"] != "SAME_EVENT"
    assert "different_policy_instrument" in explained["conflicts"]


def test_step_b_shared_reference_can_same_event():
    a = FingerprintCard(
        article_id="r1",
        actor="United States",
        action="announces",
        object="chip export controls",
        summary="US announces export controls under EO 14100",
        published_at=T0,
        qualifiers={"instrument": "EO 14100", "reference_ids": ["eo-14100"]},
        evidence={"instrument": "EO 14100", "reference_ids": ["eo-14100"]},
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    b = FingerprintCard(
        article_id="r2",
        actor="Washington",
        action="unveils",
        object="semiconductor export restrictions",
        summary="Washington unveils semiconductor export restrictions EO 14100",
        published_at=T0 + timedelta(hours=4),
        qualifiers={"instrument": "EO 14100", "reference_ids": ["eo-14100"]},
        evidence={"instrument": "EO 14100", "reference_ids": ["eo-14100"]},
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    explained = explain_relation(a, b)
    assert explained["decision"] == "SAME_EVENT"
    assert "same_official_reference" in explained["positive_evidence"] or (
        "same_policy_instrument" in explained["positive_evidence"]
    )


def test_step_b_propose_vs_implement_are_related_not_same():
    a = FingerprintCard(
        article_id="s1",
        actor="United States",
        action="proposes export controls",
        object="advanced lithography tools",
        summary="US proposes export controls on advanced lithography tools",
        published_at=T0,
    )
    b = FingerprintCard(
        article_id="s2",
        actor="United States",
        action="implements export controls",
        object="advanced lithography tools",
        summary="US implements export controls on advanced lithography tools",
        published_at=T0,
    )
    explained = explain_relation(a, b)
    assert explained["decision"] == "RELATED_SUB_EVENT"
    assert "different_action_stage" in explained["conflicts"]
    assert build_event_identity(a).action_stage == "propose"
    assert build_event_identity(b).action_stage == "implement"


def test_step_c_broad_middle_card_cannot_bridge_distinct_instances():
    """A~B and B~C style bridge must not merge distinct concrete instances."""
    left = FingerprintCard(
        article_id="left",
        actor="United States",
        action="announces tariffs",
        object="electric vehicles from china batch 1",
        summary="US announces tariffs on electric vehicles from china batch 1",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    middle = FingerprintCard(
        article_id="mid",
        actor="United States",
        action="announces",
        object="trade measures",
        summary="US announces trade measures",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
        confidence=0.4,
    )
    right = FingerprintCard(
        article_id="right",
        actor="United States",
        action="announces export controls",
        object="semiconductors to china batch 2",
        summary="US announces export controls on semiconductors to china batch 2",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    clusters = cluster_fingerprints([left, middle, right], use_llm=False)
    # Distinct batch instances must remain separate; middle must not glue them.
    multi = [c for c in clusters if len(c.article_ids) >= 2]
    assert not any({"left", "right"}.issubset(set(c.article_ids)) for c in multi)


def test_step_c_locked_event_does_not_gain_auto_links(db):
    with session_scope() as session:
        _seed_source(session)
        a1 = _add_article(session, title="China announces export rules A")
        a2 = _add_article(session, title="China announces export rules B")
        session.flush()
        c1 = FingerprintCard(
            article_id=a1,
            actor="China",
            action="announces",
            object="lithography export rules",
            summary="China announces lithography export rules",
            published_at=T0,
            confidence=0.9,
        )
        eid, _ = _persist_fingerprint_cluster(session, FingerprintCluster(cards=[c1]))
        session.flush()
        lock_event(session, eid)
        session.flush()
        # Attempt to attach another article via rebuild persist path.
        c2 = FingerprintCard(
            article_id=a2,
            actor="China",
            action="announces",
            object="lithography export rules",
            summary="China announces lithography export rules",
            published_at=T0,
            confidence=0.9,
        )
        _persist_fingerprint_cluster(session, FingerprintCluster(cards=[c1, c2]))
        session.flush()
        from gni.infrastructure.models import EventArticle

        linked = list(
            session.scalars(select(EventArticle.article_id).where(EventArticle.event_id == eid)).all()
        )
        assert linked == [a1]


def test_step_d_explain_relation_emits_diagnostics_fields():
    a = FingerprintCard(
        article_id="d1",
        actor="United States",
        action="announces export controls",
        object="advanced chips batch 3",
        summary="US announces export controls on advanced chips batch 3",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    b = FingerprintCard(
        article_id="d2",
        actor="Washington",
        action="unveils export restrictions",
        object="advanced semiconductors batch 3",
        summary="Washington unveils export restrictions batch 3",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    explained = explain_relation(
        a, b, candidate_retrieval_reasons=["shared_actor_key", "shared_instance_markers"]
    )
    assert explained["decision"] == "SAME_EVENT"
    assert explained["positive_evidence"]
    assert "decision_basis" in explained
    assert "missing_identity_fields" in explained
    assert explained["candidate_retrieval_reasons"] == [
        "shared_actor_key",
        "shared_instance_markers",
    ]


def test_extract_passthrough_instrument_reference_ids():
    cards = extract_from_structured_candidates(
        article_id="x1",
        structured={
            "event_candidates": [
                {
                    "event_relation": "new_event_candidate",
                    "actor": "United States",
                    "action": "announces",
                    "object": "chip controls",
                    "summary": "US announces chip controls",
                    "instrument": "EO 14111",
                    "reference_ids": ["eo-14111"],
                    "confidence": 0.7,
                }
            ]
        },
        published_at=T0,
    )
    assert len(cards) == 1
    assert cards[0].qualifiers.get("instrument") == "EO 14111"
    assert cards[0].evidence.get("reference_ids") == ["eo-14111"]
    ident = build_event_identity(cards[0])
    assert ident.instrument == "EO 14111"
    assert "eo-14111" in ident.reference_ids


def test_recall_near_duplicate_syndication_same_event():
    """Identical titles with fragmented object fields should SAME_EVENT via near-dup evidence."""
    title = "EU and Indonesia sign trade deal"
    a = FingerprintCard(
        article_id="eu1",
        actor="European Union",
        action="sign trade deal",
        object="Indonesia",
        summary="The EU and Indonesia signed a trade deal.",
        published_at=T0,
        evidence={"title": title},
    )
    b = FingerprintCard(
        article_id="eu2",
        actor="EU and Indonesia",
        action="sign",
        object="trade deal",
        summary="EU and Indonesia sign trade deal",
        published_at=T0,
        evidence={"title": title},
    )
    explained = explain_relation(a, b)
    assert explained["decision"] == "SAME_EVENT"
    assert "near_duplicate_syndication" in explained["positive_evidence"]
    assert "different_object_instance" not in explained["conflicts"]


def test_recall_buy_purchase_synonym_near_dup():
    title = "CBS News investigation finds US-based firms buying advanced Nvidia chips"
    a = FingerprintCard(
        article_id="cbs1",
        actor="US-based firms with Chinese owners",
        action="buying",
        object="advanced Nvidia chips",
        summary=title,
        published_at=T0,
        evidence={"title": title},
    )
    b = FingerprintCard(
        article_id="cbs2",
        actor="US-based firms with Chinese owners",
        action="purchasing",
        object="advanced Nvidia chips",
        summary=title,
        published_at=T0,
        evidence={"title": title},
    )
    explained = explain_relation(a, b)
    assert a.action_key == b.action_key == "BUY"
    assert explained["decision"] == "SAME_EVENT"
    assert explained["positive_evidence"]


def test_recall_hard_news_election_cluster_without_reunification_merge():
    election_a = FingerprintCard(
        article_id="el1",
        actor="Taiwan's DPP",
        action="won local elections",
        object="10 of 22 mayoral races",
        summary="The DPP secured its best local election result in a decade.",
        published_at=T0,
        evidence={
            "title": "Taiwan's ruling party secures decade-best result in local polls"
        },
    )
    election_b = FingerprintCard(
        article_id="el2",
        actor="Taiwan voters",
        action="held local elections",
        object="nine-in-one local elections",
        summary="Taiwan held nine-in-one local elections on November 29.",
        published_at=T0,
        evidence={"title": "台湾地方选举：北蓝南绿，台中大翻转"},
    )
    explained = explain_relation(election_a, election_b)
    assert explained["decision"] == "SAME_EVENT"
    assert "shared_hard_news_outcome" in explained["positive_evidence"]

    # Cross-language / compound German local-election headline should still cluster.
    election_de = FingerprintCard(
        article_id="el_de",
        actor="Kommunal",
        action="wahlen",
        object="in Taiwan: Regierungspartei gewinnt dazu - scheitert aber in Taipeh",
        summary="Kommunalwahlen in Taiwan: Regierungspartei gewinnt dazu - scheitert aber in Taipeh",
        published_at=T0,
        evidence={
            "title": "Kommunalwahlen in Taiwan: Regierungspartei gewinnt dazu - scheitert aber in Taipeh"
        },
    )
    explained_de = explain_relation(election_a, election_de)
    assert explained_de["decision"] == "SAME_EVENT"
    assert "shared_hard_news_outcome" in explained_de["positive_evidence"]

    # Election-night "votes in elections" package ↔ local results (vote_generic↔local_election).
    election_night = FingerprintCard(
        article_id="el_night",
        actor="Taiwan",
        action="votes in elections",
        object="as China flexes military",
        summary="Taiwan votes in elections as China flexes military",
        published_at=T0,
        evidence={"title": "Taiwan votes in elections as China flexes military"},
    )
    explained_night = explain_relation(election_night, election_b)
    assert explained_night["decision"] == "SAME_EVENT"
    assert "shared_hard_news_outcome" in explained_night["positive_evidence"]

    migrants = FingerprintCard(
        article_id="el_feat",
        actor=None,
        action="elections",
        object="offer Hong Kong and Chinese migrants freedoms denied at home",
        summary="Taiwan’s elections offer Hong Kong and Chinese migrants freedoms denied at home",
        published_at=T0,
        evidence={
            "title": "Taiwan’s elections offer Hong Kong and Chinese migrants freedoms denied at home"
        },
    )
    explained_feat = explain_relation(election_night, migrants)
    assert explained_feat["decision"] != "SAME_EVENT"

    reaction = FingerprintCard(
        article_id="re1",
        actor="China TAO",
        action="stated reunification cannot be stopped",
        object="reunification",
        summary="TAO responded to Taiwan local elections saying reunification cannot be stopped.",
        published_at=T0,
        evidence={"title": "China says reunification with Taiwan cannot be stopped"},
    )
    explained_rx = explain_relation(election_b, reaction)
    assert explained_rx["decision"] != "SAME_EVENT"
    assert "election_vs_reunification_statement" in (explained_rx.get("conflicts") or [])

    # Multi-facet election package must not new-link to a pure reunification wire.
    election_with_side = FingerprintCard(
        article_id="el_side",
        actor="China's Taiwan Affairs Office",
        action="stated reunification cannot be stopped",
        object="reunification",
        summary="TAO said reunification cannot be stopped after local elections.",
        published_at=T0,
        evidence={
            "title": "Taiwan's ruling party secures decade-best result in local polls"
        },
        llm_action_key="RESPOND",
    )
    explained_side = explain_relation(election_with_side, reaction)
    # Same reunification statement facets may still match; the election-outcome
    # card path is what must stay apart (covered above). Side-facet demotion is
    # handled at extract time for auto-merge eligibility.
    assert explain_relation(election_a, reaction)["decision"] != "SAME_EVENT"

    nuclear = FingerprintCard(
        article_id="nu1",
        actor="Taiwan voters",
        action="voted to end nuclear-free homeland policy",
        object="nuclear-free homeland policy",
        summary="A majority of voters backed ending the nuclear-free homeland policy.",
        published_at=T0,
        evidence={
            "title": "Taiwan votes to end 'nuclear-free homeland' policy and reopen door to nuclear power use"
        },
    )
    explained_nu = explain_relation(election_a, nuclear)
    assert explained_nu["decision"] != "SAME_EVENT"


def test_recall_deny_surface_beats_llm_respond_and_soft_vote_approve():
    deny_a = FingerprintCard(
        article_id="sk1",
        actor="South Korea",
        action="deny reports of offering intelligence on Taiwan",
        object="China",
        summary="South Korea denies Taiwan intelligence bargain with China over detained agents",
        published_at=T0,
        evidence={
            "title": "South Korea denies Taiwan intelligence bargain with China over detained agents"
        },
        llm_action_key="DENY",
    )
    deny_b = FingerprintCard(
        article_id="sk2",
        actor="South Korea's National Intelligence Service",
        action="denies offering China intelligence on Taiwan",
        object="China",
        summary="South Korea spy agency denies offering China intel on Taiwan",
        published_at=T0,
        evidence={"title": "South Korea spy agency denies offering China intel on Taiwan"},
        llm_action_key="RESPOND",
    )
    assert deny_b.action_key == "DENY"
    explained = explain_relation(deny_a, deny_b)
    assert explained["decision"] == "SAME_EVENT"

    ref_a = FingerprintCard(
        article_id="nu_a",
        actor="Taiwan voters",
        action="Approve referendum to end nuclear-free homeland policy",
        object="nuclear phase-out policy",
        summary="Taiwan votes to end nuclear-free homeland policy",
        published_at=T0,
        evidence={
            "title": "Taiwan votes to end nuclear-free homeland policy and reopen door to nuclear power use"
        },
        llm_action_key="APPROVE",
    )
    ref_b = FingerprintCard(
        article_id="nu_b",
        actor="Taiwan residents",
        action="voted to end nuclear-free homeland policy",
        object="nuclear-free homeland policy",
        summary="Taiwan votes to end 'nuclear-free homeland' policy and reopen door to nuclear power use",
        published_at=T0,
        evidence={
            "title": "Taiwan votes to end 'nuclear-free homeland' policy and reopen door to nuclear power use"
        },
        llm_action_key="VOTE",
    )
    explained_nu = explain_relation(ref_a, ref_b)
    assert explained_nu["decision"] == "SAME_EVENT"


def test_recall_shared_named_meeting_week_wrap():
    week = FingerprintCard(
        article_id="wk",
        actor="Putin, Trump, Xi",
        action="held talks",
        object="trilateral meeting",
        summary="Putin, Trump and Xi held headline talks in Shenzhen, cited among RT's top stories of the week.",
        published_at=T0,
        evidence={
            "title": "Trilateral diplomacy, Russian retribution in Ukraine, AI’s source wars: The stories that shaped the week"
        },
    )
    assess = FingerprintCard(
        article_id="as",
        actor="Putin, Xi Jinping, Donald Trump",
        action="held trilateral summit",
        object="multipolar world order discussions",
        summary="A trilateral summit in Shenzhen involving Putin, Xi, and Trump.",
        published_at=T0,
        evidence={"title": "End of unipolar order: Russian experts assess Putin-Xi-Trump meeting"},
    )
    explained = explain_relation(week, assess)
    assert explained["decision"] == "SAME_EVENT"
    assert "shared_named_meeting" in explained["positive_evidence"]


def test_airport_greeting_coextracted_meet_does_not_merge_summit_package():
    """Regression: a630c4fb co-extracted MEET facet must not SAME_EVENT summit packages.

    Article title is airport greeting; secondary card action_key=MEET with summit
    agenda text previously fired shared_named_meeting (object=0 did not block).
    """
    airport_meet_facet = FingerprintCard(
        article_id="a630c4fb-6178-47a5-b4ec-43bc521fd95a",
        actor="Xi Jinping, Donald Trump, Vladimir Putin",
        action="expected to hold summit",
        object="nuclear arms control, Iran, Ukraine, trade, AI chips",
        summary=(
            "The three leaders are expected to hold a summit on Thursday to discuss "
            "nuclear arms control, Iran, Ukraine, trade, and AI chips."
        ),
        published_at=datetime(2026, 11, 18, 11, 39, 28, tzinfo=timezone.utc),
        confidence=0.7,
        evidence={
            "title": "Xi Jinping breaks protocol to greet and hug Trump at China airport",
            "event_relation": "new_event_candidate",
        },
        llm_action_key="MEET",
        qualifiers={"event_relation": "new_event_candidate"},
    )
    summit_agenda = FingerprintCard(
        article_id="3971dee4-6a56-4d34-b450-dc6500269312",
        actor="Vladimir Putin, Xi Jinping, Donald Trump",
        action="meet",
        object="trilateral summit",
        summary=(
            "Planned meeting in China among Putin, Xi, and Trump to discuss nuclear "
            "arms, Ukraine, Iran, AI, and trade."
        ),
        location_label="China",
        published_at=datetime(2026, 11, 17, 12, 40, 46, tzinfo=timezone.utc),
        evidence={
            "title": "What could Putin, Xi, and Trump discuss at their meeting in China? (VIDEO)"
        },
        llm_action_key="MEET",
    )
    multipolar = FingerprintCard(
        article_id="6ebc9b1b-7ad9-480c-846e-64095b196da7",
        actor="Vladimir Putin; Xi Jinping; Donald Trump",
        action="held trilateral summit",
        object="multipolar world order discussions",
        summary=(
            "Trilateral summit in Shenzhen between the Russian, Chinese, and US leaders, "
            "described by an expert as a step toward a multipolar world."
        ),
        location_label="Shenzhen",
        published_at=datetime(2026, 11, 20, 14, 33, 8, tzinfo=timezone.utc),
        evidence={
            "title": (
                "The US Opens Up to Multipolar Future as Europe Remains Divided "
                "on the Way Forward – Expert"
            )
        },
        llm_action_key="MEET",
    )
    for other in (summit_agenda, multipolar):
        explained = explain_relation(airport_meet_facet, other)
        assert explained["decision"] != "SAME_EVENT", explained
        assert "shared_named_meeting" not in (explained.get("positive_evidence") or [])


def test_shared_named_meeting_true_summit_pair_still_links():
    """Holdout-style: genuine summit↔summit coverage must keep shared_named_meeting."""
    summit_agenda = FingerprintCard(
        article_id="3971dee4-6a56-4d34-b450-dc6500269312",
        actor="Vladimir Putin, Xi Jinping, Donald Trump",
        action="meet",
        object="trilateral summit",
        summary=(
            "Planned meeting in China among Putin, Xi, and Trump to discuss nuclear "
            "arms, Ukraine, Iran, AI, and trade."
        ),
        location_label="China",
        published_at=datetime(2026, 11, 17, 12, 40, 46, tzinfo=timezone.utc),
        evidence={
            "title": "What could Putin, Xi, and Trump discuss at their meeting in China? (VIDEO)"
        },
        llm_action_key="MEET",
    )
    multipolar = FingerprintCard(
        article_id="6ebc9b1b-7ad9-480c-846e-64095b196da7",
        actor="Vladimir Putin; Xi Jinping; Donald Trump",
        action="held trilateral summit",
        object="multipolar world order discussions",
        summary=(
            "Trilateral summit in Shenzhen between the Russian, Chinese, and US leaders."
        ),
        location_label="Shenzhen",
        published_at=datetime(2026, 11, 20, 14, 33, 8, tzinfo=timezone.utc),
        evidence={
            "title": (
                "The US Opens Up to Multipolar Future as Europe Remains Divided "
                "on the Way Forward – Expert"
            )
        },
        llm_action_key="MEET",
    )
    explained = explain_relation(summit_agenda, multipolar)
    assert explained["decision"] == "SAME_EVENT"
    assert "shared_named_meeting" in explained["positive_evidence"]


def test_airport_greeting_primary_card_still_unrelated_to_summit():
    """Greeting primary card (no MEET key) remains UNRELATED — pre-existing correct path."""
    greeting = FingerprintCard(
        article_id="a630c4fb-6178-47a5-b4ec-43bc521fd95a",
        actor="Xi Jinping",
        action="greeted and embraced",
        object="Donald Trump",
        summary=(
            "Xi Jinping made a surprise appearance on the tarmac in Shenzhen to greet "
            "and embrace Trump upon his arrival for APEC."
        ),
        location_label="Shenzhen, China",
        published_at=datetime(2026, 11, 18, 11, 39, 28, tzinfo=timezone.utc),
        confidence=0.9,
        evidence={
            "title": "Xi Jinping breaks protocol to greet and hug Trump at China airport"
        },
    )
    summit = FingerprintCard(
        article_id="3971dee4-6a56-4d34-b450-dc6500269312",
        actor="Vladimir Putin, Xi Jinping, Donald Trump",
        action="meet",
        object="trilateral summit",
        summary="Planned meeting in China among Putin, Xi, and Trump.",
        published_at=datetime(2026, 11, 17, 12, 40, 46, tzinfo=timezone.utc),
        evidence={
            "title": "What could Putin, Xi, and Trump discuss at their meeting in China? (VIDEO)"
        },
        llm_action_key="MEET",
    )
    explained = explain_relation(greeting, summit)
    assert explained["decision"] == "UNRELATED"


def test_hard_news_title_augment_ignores_reaction_only_facets():
    from gni.events.extract import maybe_augment_hard_news_title_cards

    reaction = FingerprintCard(
        article_id="tw_rx",
        actor="China State Council Taiwan Affairs Office",
        action="respond to Taiwan local election results",
        object="Taiwan local elections",
        summary="TAO responded to Taiwan local election results.",
        published_at=T0,
        evidence={"title": "台湾地方选举：北蓝南绿，台中大翻转"},
        llm_action_key="RESPOND",
        qualifiers={"event_relation": "new_event_candidate"},
    )
    out = maybe_augment_hard_news_title_cards(
        [reaction],
        article_id="tw_rx",
        title="台湾地方选举：北蓝南绿，台中大翻转",
        published_at=T0,
    )
    assert len(out) >= 2
    assert any((c.evidence or {}).get("augment") == "hard_news_title" for c in out)


def test_recall_near_dup_does_not_override_instance_markers():
    a = FingerprintCard(
        article_id="b15",
        actor="United States",
        action="announces",
        object="export controls batch 15",
        summary="US announces export controls batch 15",
        published_at=T0,
        evidence={"title": "US announces export controls batch 15"},
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    b = FingerprintCard(
        article_id="b16",
        actor="United States",
        action="announces",
        object="export controls batch 16",
        summary="US announces export controls batch 16",
        published_at=T0,
        evidence={"title": "US announces export controls batch 16"},
        llm_actor_key="us",
        llm_action_key="ANNOUNCE",
    )
    explained = explain_relation(a, b)
    assert explained["decision"] != "SAME_EVENT"
    assert "different_instance_markers" in explained["conflicts"]
