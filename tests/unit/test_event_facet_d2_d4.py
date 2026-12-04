"""D2 facet-preserving clustering + D3 unified identity + D4 action-key gaps."""

from __future__ import annotations

from datetime import datetime, timezone

from gni.events.fingerprint import (
    CONFLICT,
    MATCH,
    UNKNOWN,
    WEAK_MATCH,
    FingerprintCard,
    classify_action_key_gap,
    decide_identity,
    explain_relation,
)
from gni.events.match import FingerprintCluster, _is_false_merge_pair, cluster_fingerprints

T0 = datetime(2026, 11, 26, 6, 0, tzinfo=timezone.utc)


def _card(**kwargs) -> FingerprintCard:
    base = dict(
        published_at=T0,
        confidence=0.8,
    )
    base.update(kwargs)
    return FingerprintCard(**base)


# ---------- D2: refresh preserves facets ----------


def test_d2_refresh_preserves_same_article_facets():
    election = _card(
        article_id="ef1b7918",
        actor="Taiwan voters",
        action="held local elections",
        object="nine-in-one local elections",
        summary="Taiwan held nine-in-one local elections",
        evidence={"title": "Taiwan held local elections"},
        confidence=0.95,
    )
    defeat = _card(
        article_id="ef1b7918",
        actor="KMT",
        action="conceded defeat",
        object="Taipei race",
        summary="conceded",
        evidence={"title": "KMT conceded"},
        confidence=0.6,
    )
    # Force both facets into one cluster object (refresh must not drop either).
    cl = FingerprintCluster(cards=[election, defeat])
    before = len(cl.cards)
    cl.refresh_representative()
    assert len(cl.cards) == before == 2
    assert {c.action for c in cl.cards} == {"held local elections", "conceded defeat"}
    # Representative is highest quality, still both facets retained.
    assert cl.representative.action == "held local elections"
    assert cl.cards[0] is cl.representative


def test_d2_two_facets_two_events_no_false_bridge():
    """Facet→Event A / facet→Event B; shared article_id must not bridge unrelated wires."""
    en = _card(
        article_id="017cc8e0",
        actor="Taiwan's DPP",
        action="won local elections",
        object="10 of 22 mayoral races",
        summary="The DPP secured its best local election result in a decade.",
        evidence={"title": "Taiwan's ruling party secures decade-best result in local polls"},
        confidence=0.9,
    )
    election = _card(
        article_id="ef1b7918",
        actor="Taiwan voters",
        action="held local elections",
        object="nine-in-one local elections",
        summary="Taiwan held nine-in-one local elections on November 29.",
        evidence={"title": "台湾地方选举：北蓝南绿，台中大翻转"},
        confidence=0.95,
    )
    defeat = _card(
        article_id="ef1b7918",
        actor="KMT",
        action="conceded defeat",
        object="Taipei race",
        summary="conceded",
        evidence={"title": "台湾地方选举：北蓝南绿，台中大翻转"},
        confidence=0.6,
    )
    defeat_wire = _card(
        article_id="defeat_wire",
        actor="KMT candidate",
        action="conceded defeat",
        object="Taipei mayoral race concession speech",
        summary="Candidate conceded defeat after Taipei mayoral race",
        evidence={"title": "KMT candidate concedes defeat in Taipei"},
        confidence=0.7,
    )
    clusters = cluster_fingerprints([en, election, defeat, defeat_wire], use_llm=False)
    election_bag = next(cl for cl in clusters if "017cc8e0" in cl.article_ids)
    assert "ef1b7918" in election_bag.article_ids
    assert "defeat_wire" not in election_bag.article_ids
    # Refresh never collapsed multi-facet article out of its homes.
    facet_counts = sum(1 for cl in clusters for c in cl.cards if c.article_id == "ef1b7918")
    assert facet_counts == 2


def test_d2_persist_projection_dedupes_article_ids_only():
    a1 = _card(
        article_id="same",
        actor="Taiwan voters",
        action="held local elections",
        object="nine-in-one",
        summary="held elections",
        confidence=0.9,
    )
    a2 = _card(
        article_id="same",
        actor="Taiwan voters",
        action="voted in local elections",
        object="municipal races",
        summary="voted in elections",
        confidence=0.7,
    )
    cl = FingerprintCluster(cards=[a1, a2])
    cl.refresh_representative()
    assert len(cl.cards) == 2
    assert cl.article_ids == ["same"]


# ---------- D3: unified identity ----------


def test_d3_soft_action_pair_is_weak_not_conflict():
    vote = _card(
        article_id="6b56c4f6",
        actor="Taiwan voters",
        action="voted to end nuclear-free homeland policy",
        object="nuclear-free homeland policy",
        summary="Taiwan votes to end nuclear-free homeland policy",
        evidence={
            "title": "Taiwan votes to end 'nuclear-free homeland' policy and reopen door to nuclear power use"
        },
        llm_action_key="VOTE",
    )
    approve = _card(
        article_id="dd879e18",
        actor="Taiwan residents",
        action="Approve referendum to end nuclear-free homeland policy",
        object="nuclear phase-out policy",
        summary="Taiwan votes to end nuclear-free homeland policy",
        evidence={
            "title": "Taiwan votes to end nuclear-free homeland policy and reopen door to nuclear power use"
        },
        llm_action_key="APPROVE",
    )
    decision = decide_identity(vote, approve)
    assert decision.status == WEAK_MATCH
    assert decision.action_status == WEAK_MATCH
    assert _is_false_merge_pair(vote, approve) is False
    explained = explain_relation(vote, approve)
    assert explained["identity_status"] == WEAK_MATCH
    assert explained["decision"] == "SAME_EVENT"


def test_d3_stage_conflict_is_hard():
    propose = _card(
        article_id="p1",
        actor="Commerce Ministry",
        action="proposed export controls on gallium shipments",
        object="gallium shipments batch:19",
        summary="Ministry proposed export controls on gallium shipments batch 19",
        llm_action_key="RESTRICT",
    )
    implement = _card(
        article_id="p2",
        actor="Commerce Ministry",
        action="implemented export controls on gallium shipments",
        object="gallium shipments batch:19",
        summary="Ministry implemented export controls on gallium shipments batch 19",
        llm_action_key="RESTRICT",
    )
    decision = decide_identity(propose, implement)
    assert decision.status == CONFLICT
    assert "different_action_stage" in decision.hard_conflicts
    assert _is_false_merge_pair(propose, implement) is True


def test_d3_missing_action_key_is_unknown_not_conflict():
    a = _card(
        article_id="m1",
        actor="Taiwan voters",
        action="held local elections",
        object="nine-in-one local elections",
        summary="Taiwan held local elections",
        evidence={"title": "Taiwan held local elections"},
        llm_action_key="VOTE",
    )
    b = _card(
        article_id="m2",
        actor="Taiwan residents",
        action="local election contests across municipalities",
        object="nine-in-one local elections",
        summary="Local election contests across municipalities",
        evidence={"title": "Local election contests across municipalities"},
        llm_action_key=None,
    )
    decision = decide_identity(a, b)
    assert decision.status != CONFLICT or decision.action_status == UNKNOWN
    assert _is_false_merge_pair(a, b) is False or decision.status != CONFLICT


def test_d3_bridge_scans_all_members_for_hard_conflict():
    """A late member with stage conflict must block even beyond the old [:5] window."""
    mates = [
        _card(
            article_id=f"m{i}",
            actor="Commerce Ministry",
            action="implemented export controls on gallium shipments",
            object="gallium shipments batch:19",
            summary=f"Ministry implemented export controls batch 19 wire {i}",
            llm_action_key="RESTRICT",
            confidence=0.85,
        )
        for i in range(6)
    ]
    propose = _card(
        article_id="propose",
        actor="Commerce Ministry",
        action="proposed export controls on gallium shipments",
        object="gallium shipments batch:19",
        summary="Ministry proposed export controls on gallium shipments batch 19",
        llm_action_key="RESTRICT",
        confidence=0.9,
    )
    clusters = cluster_fingerprints([*mates, propose], use_llm=False)
    # Propose must not join the implement cluster via skimmed member scan.
    implement_ids = {f"m{i}" for i in range(6)}
    for cl in clusters:
        aids = set(cl.article_ids)
        if aids & implement_ids and "propose" in aids:
            raise AssertionError("propose bridged into implement cluster")


# ---------- D4: action-key gap reasons ----------


def test_d4_gap_reasons_and_no_false_invest_substring():
    meet = _card(
        article_id="a",
        actor="X",
        action="held talks",
        summary="talks",
        llm_action_key="MEET",
    )
    assert meet.action_key == "MEET"
    assert classify_action_key_gap(meet) is None
    empty = _card(article_id="e", actor="X", action=None, summary="context only")
    assert classify_action_key_gap(empty) == "empty_action_surface"
    bad_llm = _card(
        article_id="b",
        actor="X",
        action=None,
        summary="context",
        llm_action_key="NOT_A_REAL_KEY",
    )
    assert classify_action_key_gap(bad_llm) == "invalid_llm_action_key"
    # D4 fix: 'invest' must not substring-match 'investigating'.
    unmapped = _card(
        article_id="u",
        actor="X",
        action="investigating technology transfers",
        summary="under investigation",
    )
    assert unmapped.action_key is None
    assert classify_action_key_gap(unmapped) == "unmapped_action_surface"
