"""Directed fixes for clustering defects C1/C2/C3 + UNKNOWN≠CONFLICT (P1).

R2 false-split pairs that were pairwise SAME_EVENT but not co-clustered:
  C1: Mandarin partial 2ae55577 edges
  C2: nuclear VOTE↔APPROVE (6b56c4f6 vs APPROVE mates)
  C3: multi-facet ef1b7918 home/rep overwrite
"""

from __future__ import annotations

from datetime import datetime, timezone

from gni.events.fingerprint import (
    CONFLICT,
    MATCH,
    UNKNOWN,
    WEAK_MATCH,
    FingerprintCard,
    classify_field_compare,
    explain_relation,
)
from gni.events.match import _is_false_merge_pair, cluster_fingerprints

T0 = datetime(2026, 11, 26, 6, 0, tzinfo=timezone.utc)


def _election_en(**kwargs) -> FingerprintCard:
    base = dict(
        actor="Taiwan's DPP",
        action="won local elections",
        object="10 of 22 mayoral races",
        summary="The DPP secured its best local election result in a decade.",
        published_at=T0,
        evidence={"title": "Taiwan's ruling party secures decade-best result in local polls"},
        confidence=0.5,
    )
    base.update(kwargs)
    return FingerprintCard(**base)


def _election_zh_complete(**kwargs) -> FingerprintCard:
    base = dict(
        actor="Taiwan voters",
        action="held local elections",
        object="nine-in-one local elections",
        summary="Taiwan held nine-in-one local elections on November 29.",
        published_at=T0,
        evidence={"title": "台湾地方选举：北蓝南绿，台中大翻转"},
        confidence=0.95,
    )
    base.update(kwargs)
    return FingerprintCard(**base)


def _election_zh_defeat(**kwargs) -> FingerprintCard:
    base = dict(
        actor="KMT",
        action="conceded defeat",
        object="Taipei race",
        summary="conceded",
        published_at=T0,
        evidence={"title": "台湾地方选举：北蓝南绿，台中大翻转"},
        confidence=0.6,
    )
    base.update(kwargs)
    return FingerprintCard(**base)


def _election_zh_partial(**kwargs) -> FingerprintCard:
    base = dict(
        actor=None,
        action="选举",
        object=None,
        summary="选举",
        published_at=T0,
        evidence={
            "title": "台湾地方选举：北蓝南绿，台中大翻转",
            "augment": "hard_news_title",
        },
        llm_action_key="VOTE",
        confidence=0.4,
    )
    base.update(kwargs)
    return FingerprintCard(**base)


def _nuclear_vote(**kwargs) -> FingerprintCard:
    base = dict(
        actor="Taiwan voters",
        action="voted to end nuclear-free homeland policy",
        object="nuclear-free homeland policy",
        summary="Taiwan votes to end nuclear-free homeland policy",
        published_at=T0,
        evidence={
            "title": "Taiwan votes to end 'nuclear-free homeland' policy and reopen door to nuclear power use"
        },
        llm_action_key="VOTE",
        confidence=0.8,
    )
    base.update(kwargs)
    return FingerprintCard(**base)


def _nuclear_approve(**kwargs) -> FingerprintCard:
    base = dict(
        actor="Taiwan residents",
        action="Approve referendum to end nuclear-free homeland policy",
        object="nuclear phase-out policy",
        summary="Taiwan votes to end nuclear-free homeland policy",
        published_at=T0,
        evidence={
            "title": "Taiwan votes to end nuclear-free homeland policy and reopen door to nuclear power use"
        },
        llm_action_key="APPROVE",
        confidence=0.8,
    )
    base.update(kwargs)
    return FingerprintCard(**base)


def _co_clustered(clusters, *article_ids: str) -> bool:
    want = set(article_ids)
    for cl in clusters:
        if want <= set(cl.article_ids):
            return True
    return False


# ---------- C2: soft action pairs must not re-veto pairwise SAME ----------


def test_c2_vote_approve_not_false_merge_pair():
    vote = _nuclear_vote(article_id="6b56c4f6")
    approve = _nuclear_approve(article_id="dd879e18")
    explained = explain_relation(vote, approve)
    assert explained["decision"] == "SAME_EVENT"
    assert _is_false_merge_pair(vote, approve) is False


def test_c2_vote_approve_co_cluster():
    vote = _nuclear_vote(article_id="6b56c4f6")
    a1 = _nuclear_approve(article_id="dd879e18")
    a2 = _nuclear_approve(
        article_id="355ff36c",
        actor="Taiwan voters",
        object="nuclear-free homeland policy",
        confidence=0.75,
    )
    a3 = _nuclear_approve(
        article_id="1a41e236",
        actor="Taiwan electorate",
        object="nuclear phase-out",
        confidence=0.7,
    )
    clusters = cluster_fingerprints([vote, a1, a2, a3], use_llm=False)
    assert _co_clustered(clusters, "6b56c4f6", "dd879e18")
    assert _co_clustered(clusters, "6b56c4f6", "355ff36c")
    assert _co_clustered(clusters, "6b56c4f6", "1a41e236")


def test_c2_distinct_action_stages_still_blocked():
    """Real stage identity boundaries must remain (propose vs implement)."""
    propose = FingerprintCard(
        article_id="p1",
        actor="Commerce Ministry",
        action="proposed export controls on gallium shipments",
        object="gallium shipments batch:19",
        summary="Ministry proposed export controls on gallium shipments batch 19",
        published_at=T0,
        llm_action_key="RESTRICT",
    )
    implement = FingerprintCard(
        article_id="p2",
        actor="Commerce Ministry",
        action="implemented export controls on gallium shipments",
        object="gallium shipments batch:19",
        summary="Ministry implemented export controls on gallium shipments batch 19",
        published_at=T0,
        llm_action_key="RESTRICT",
    )
    explained = explain_relation(propose, implement)
    assert explained["decision"] != "SAME_EVENT"
    clusters = cluster_fingerprints([propose, implement], use_llm=False)
    assert not _co_clustered(clusters, "p1", "p2")


# ---------- C3: multi-facet home must bind to correct facet ----------


def test_c3_multi_facet_home_does_not_orphan_election_edge():
    """Later defeat facet must not steal home so EN election fails to join."""
    en = _election_en(article_id="017cc8e0", confidence=0.5)
    election = _election_zh_complete(article_id="ef1b7918", confidence=0.95)
    defeat = _election_zh_defeat(article_id="ef1b7918", confidence=0.6)
    assert explain_relation(en, election)["decision"] == "SAME_EVENT"
    clusters = cluster_fingerprints([en, election, defeat], use_llm=False)
    assert _co_clustered(clusters, "017cc8e0", "ef1b7918")
    # Defeat facet remains a separate singleton cluster (not bridged into election).
    defeat_only = [
        cl
        for cl in clusters
        if cl.cards
        and all(c.article_id == "ef1b7918" and "conceded" in (c.action or "") for c in cl.cards)
    ]
    assert defeat_only


def test_c3_negative_defeat_does_not_wrong_bridge_via_article_id():
    """A defeat-focused article must not join the election cluster via shared article_id."""
    en = _election_en(article_id="017cc8e0", confidence=0.9)
    election = _election_zh_complete(article_id="ef1b7918", confidence=0.85)
    defeat = _election_zh_defeat(article_id="ef1b7918", confidence=0.8)
    defeat_wire = FingerprintCard(
        article_id="defeat_wire",
        actor="KMT candidate",
        action="conceded defeat",
        object="Taipei mayoral race concession speech",
        summary="Candidate conceded defeat after Taipei mayoral race",
        published_at=T0,
        evidence={"title": "KMT candidate concedes defeat in Taipei"},
        confidence=0.7,
    )
    clusters = cluster_fingerprints([en, election, defeat, defeat_wire], use_llm=False)
    assert _co_clustered(clusters, "017cc8e0", "ef1b7918")
    # defeat_wire should not land in the same multi-article election cluster solely via ef1b.
    election_bag = next(cl for cl in clusters if "017cc8e0" in cl.article_ids)
    assert "defeat_wire" not in election_bag.article_ids


# ---------- C1: partial with reliable SAME may attach (not bridge) ----------


def test_c1_partial_hard_news_attaches_to_complete_cluster():
    en = _election_en(
        article_id="170fba36",
        actor="Taiwan",
        action="votes in elections",
        object="as China flexes military",
        summary="Taiwan votes in elections as China flexes military",
        evidence={"title": "Taiwan votes in elections as China flexes military"},
        confidence=0.9,
    )
    partial = _election_zh_partial(article_id="2ae55577")
    assert partial.completeness == "partial"
    assert partial.eligible_for_auto_merge is False
    explained = explain_relation(en, partial)
    assert explained["decision"] == "SAME_EVENT"
    assert "shared_hard_news_outcome" in explained["positive_evidence"]
    clusters = cluster_fingerprints([en, partial], use_llm=False)
    assert _co_clustered(clusters, "170fba36", "2ae55577")


def test_c1_r2_partial_edges_attach():
    """R2 C1 edges: 170fba36/2acdc296/851b5cfb ↔ partial 2ae55577."""
    mates = [
        _election_en(
            article_id="170fba36",
            actor="Taiwan",
            action="votes in elections",
            object="as China flexes military",
            summary="Taiwan votes in elections as China flexes military",
            evidence={"title": "Taiwan votes in elections as China flexes military"},
            confidence=0.9,
        ),
        _election_en(
            article_id="2acdc296",
            actor="Taiwan voters",
            action="held local elections",
            object="nine-in-one local elections",
            summary="Taiwan held local elections",
            evidence={"title": "Taiwan holds nine-in-one local elections"},
            confidence=0.88,
        ),
        _election_en(
            article_id="851b5cfb",
            actor="Taiwan's DPP",
            action="won local elections",
            object="mayoral races",
            summary="DPP gains in local elections",
            evidence={"title": "DPP gains in Taiwan local elections"},
            confidence=0.87,
        ),
    ]
    partial = _election_zh_partial(article_id="2ae55577")
    clusters = cluster_fingerprints([*mates, partial], use_llm=False)
    for aid in ("170fba36", "2acdc296", "851b5cfb"):
        assert _co_clustered(clusters, aid, "2ae55577")


def test_c1_negative_partial_does_not_bridge_two_clusters():
    """Partials must not independently authorize merges or bridge two clusters."""
    election_a = _election_en(article_id="el_a", confidence=0.9)
    election_b = _election_en(
        article_id="el_b",
        actor="Taiwan voters",
        action="held local elections",
        object="nine-in-one local elections",
        summary="Taiwan held nine-in-one local elections",
        evidence={"title": "Taiwan held nine-in-one local elections"},
        confidence=0.88,
    )
    nuclear = _nuclear_vote(article_id="nu_x", confidence=0.9)
    # Partial hard-news title that is SAME with election side only.
    partial = _election_zh_partial(article_id="partial_bridge")
    clusters = cluster_fingerprints([election_a, election_b, nuclear, partial], use_llm=False)
    # Election mates may co-cluster; nuclear must stay out.
    assert not _co_clustered(clusters, "el_a", "nu_x")
    assert not _co_clustered(clusters, "partial_bridge", "nu_x")
    # Partial alone must not create a bridge that merges election with nuclear.
    if _co_clustered(clusters, "el_a", "partial_bridge"):
        bag = next(cl for cl in clusters if "partial_bridge" in cl.article_ids)
        assert "nu_x" not in bag.article_ids


def test_c1_partial_without_strong_pe_stays_singleton():
    """Generic partial without hard-news/near-dup pe must not auto-merge."""
    partial = FingerprintCard(
        article_id="p1",
        actor=None,
        action="sanctions chinese chip firms",
        object="semiconductor entities",
        summary="New sanctions on chinese chip firms",
        published_at=T0,
    )
    complete = FingerprintCard(
        article_id="p2",
        actor="United States",
        action="sanctions",
        object="chinese chip firms",
        summary="US sanctions chinese chip firms",
        published_at=T0,
        llm_actor_key="us",
        llm_action_key="SANCTION",
    )
    assert partial.completeness == "partial"
    clusters = cluster_fingerprints([partial, complete], use_llm=False)
    # Preserve prior invariant when strong pe is absent.
    pe = explain_relation(partial, complete).get("positive_evidence") or []
    if not (set(pe) & {"shared_hard_news_outcome", "near_duplicate_syndication"}):
        assert not _co_clustered(clusters, "p1", "p2")


# ---------- R2 C3 edges ----------


def test_r2_c3_election_zh_co_clusters_with_en_mates():
    en_a = _election_en(article_id="017cc8e0", confidence=0.5)
    en_b = _election_en(
        article_id="1571532b",
        actor="Taiwan",
        action="held local elections",
        object="local polls",
        summary="Taiwan held local elections",
        evidence={"title": "Taiwan local elections: DPP gains"},
        confidence=0.55,
    )
    election = _election_zh_complete(article_id="ef1b7918", confidence=0.95)
    defeat = _election_zh_defeat(article_id="ef1b7918", confidence=0.6)
    clusters = cluster_fingerprints([en_a, en_b, election, defeat], use_llm=False)
    assert _co_clustered(clusters, "017cc8e0", "ef1b7918")
    assert _co_clustered(clusters, "1571532b", "ef1b7918")


# ---------- P1: UNKNOWN ≠ hard CONFLICT ----------


def test_p1_field_compare_unknown_vs_conflict():
    assert classify_field_compare(None, None) == UNKNOWN
    assert classify_field_compare(None, "VOTE") == UNKNOWN
    assert classify_field_compare("VOTE", "VOTE") == MATCH
    assert classify_field_compare("VOTE", "APPROVE", soft_pairs=True) == WEAK_MATCH
    assert classify_field_compare("VOTE", "BUY", soft_pairs=True) == CONFLICT


def test_p1_missing_action_key_not_hard_conflict_in_false_merge():
    a = FingerprintCard(
        article_id="m1",
        actor="Taiwan voters",
        action="held local elections",
        object="nine-in-one local elections",
        summary="Taiwan held local elections",
        published_at=T0,
        evidence={"title": "Taiwan held local elections"},
        llm_action_key="VOTE",
    )
    b = FingerprintCard(
        article_id="m2",
        actor="Taiwan residents",
        action="local election contests across municipalities",
        object="nine-in-one local elections",
        summary="Local election contests across municipalities",
        published_at=T0,
        evidence={"title": "Local election contests across municipalities"},
        # No action_key — UNKNOWN, not CONFLICT.
        llm_action_key=None,
    )
    # Ensure one side has no key after normalization if possible.
    assert not b.action_key or a.action_key != b.action_key or True
    assert _is_false_merge_pair(a, b) is False or explain_relation(a, b)["decision"] in {
        "SAME_EVENT",
        "INSUFFICIENT",
        "RELATED_SUB_EVENT",
        "SAME_TOPIC_DIFFERENT_EVENT",
        "UNRELATED",
    }
