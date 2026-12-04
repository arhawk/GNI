"""D1 — evaluation integrity: null-safe rates + layered retrieval/pairwise/cluster metrics."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest
from sqlalchemy import func, select

from gni.core.config import get_settings
from gni.events.eval_dry_run import (
    GoldPair,
    _manual_precision,
    build_synthetic_evaluation_corpus,
    clusters_to_facet_pairs,
    clusters_to_pairs,
    evaluate_linking_layers,
    run_dry_run_evaluation,
)
from gni.events.fingerprint import FingerprintCard
from gni.events.match import FingerprintCluster, facet_id
from gni.infrastructure.db import ensure_schema, reset_engine, session_scope
from gni.infrastructure.models import Event, EventArticle


@pytest.fixture()
def db(tmp_path, monkeypatch):
    db_path = tmp_path / "eval_d1.sqlite"
    monkeypatch.setenv("GNI_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    reset_engine()
    ensure_schema()
    yield
    reset_engine()
    get_settings.cache_clear()


def _card(
    article_id: str,
    *,
    actor: str = "United States",
    action: str = "announces",
    obj: str = "export controls",
    action_key: str = "ANNOUNCE",
    actor_key: str = "us",
    summary: str | None = None,
) -> FingerprintCard:
    return FingerprintCard(
        article_id=article_id,
        actor=actor,
        action=action,
        object=obj,
        summary=summary or f"{actor} {action} {obj}",
        llm_actor_key=actor_key,
        llm_action_key=action_key,
        confidence=0.8,
        published_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
        evidence={"title": f"{actor} {action} {obj}"},
    )


def test_manual_precision_no_gold_is_not_evaluated_null_rates():
    out = _manual_precision({("a", "b")}, [])
    assert out["status"] == "not_evaluated"
    assert out["sample_size_pairs"] == 0
    assert out["linking_precision"] is None
    assert out["linking_recall"] is None
    assert out["false_merge_rate"] is None
    assert out["false_split_rate"] is None


def test_manual_precision_empty_predicted_gold_neg_only_null_fmr():
    gold = [GoldPair("a", "b", False, "trap")]
    out = _manual_precision(set(), gold)
    assert out["sample_size_pairs"] == 1
    assert out["tn"] == 1
    # No predicted positives → precision/FMR denom missing → null (not 0).
    assert out["linking_precision"] is None
    assert out["false_merge_rate"] is None
    assert out["linking_recall"] is None  # no gold positives
    assert out["false_split_rate"] is None
    assert out["status"] == "insufficient_sample"


def test_manual_precision_scores_checked_pairs():
    gold = [
        GoldPair("a", "b", True, "same"),
        GoldPair("c", "d", False, "diff"),
    ]
    proposed = {("a", "b"), ("c", "d")}
    out = _manual_precision(proposed, gold)
    assert out["tp"] == 1
    assert out["fp"] == 1
    assert out["linking_precision"] == pytest.approx(0.5)
    assert out["false_merge_rate"] == pytest.approx(0.5)
    assert out["linking_recall"] == pytest.approx(1.0)
    assert out["status"] == "evaluated"


def test_facet_id_stable_and_cluster_facet_pairs_distinct_from_article():
    c1 = _card("art1", action="votes", action_key="VOTE", obj="local election", summary="election")
    c2 = _card(
        "art1",
        action="says reunification",
        action_key="RESPOND",
        obj="reunification",
        summary="reunification cannot be stopped",
    )
    c3 = _card("art2", action="votes", action_key="VOTE", obj="local election", summary="election")
    assert facet_id(c1) != facet_id(c2)
    assert facet_id(c1).startswith("art1")
    cl = FingerprintCluster(cards=[c1, c2, c3])
    art_pairs = clusters_to_pairs([cl])
    facet_pairs = clusters_to_facet_pairs([cl])
    assert art_pairs == {("art1", "art2")}
    assert len(facet_pairs) == 3  # c1-c2, c1-c3, c2-c3
    fa, fb = sorted([facet_id(c1), facet_id(c2)])
    assert (fa, fb) in facet_pairs


def test_evaluate_layers_separates_retrieval_miss_from_pairwise(db):
    """Gold positive never retrieved → retrieval FN; not counted in conditional pairwise denom."""
    cards = [
        _card("a1", obj="batch unique_alpha_zzz", summary="US announces batch unique_alpha_zzz"),
        _card("b1", obj="batch unique_beta_yyy", summary="US announces batch unique_beta_yyy"),
    ]
    # Gold says they should link, but distinct objects → unlikely to retrieve each other.
    gold = [GoldPair("a1", "b1", True, "forced_gold")]
    layers = evaluate_linking_layers(
        gold=gold,
        proposed_article_pairs=set(),
        proposed_facet_pairs=set(),
        cards=cards,
    )
    assert layers["status"] in {"evaluated", "insufficient_sample"}
    ret = layers["layers"]["candidate_retrieval"]
    # Either retrieved or missed — both valid; if missed, conditional pairwise has empty denom.
    if ret["retrieval_miss_count"] == 1:
        assert ret["value"] == 0.0
        cond = layers["layers"]["pairwise_conditional_on_retrieval"]
        assert cond["sample_size_pairs"] == 0
        assert cond["precision"] is None
        assert cond["recall"] is None
        assert cond["false_merge_rate"] is None
        all_pw = layers["layers"]["pairwise_all_gold_retrieval_miss_as_fn"]
        assert all_pw["fn"] == 1
        assert all_pw["retrieval_miss_as_fn"] == 1
    cluster = layers["layers"]["cluster_article"]
    assert cluster["fn"] == 1
    assert cluster["false_split_rate"] == pytest.approx(1.0)


def test_evaluate_layers_no_gold_not_evaluated():
    layers = evaluate_linking_layers(
        gold=[],
        proposed_article_pairs={("a", "b")},
        proposed_facet_pairs=set(),
        cards=[],
    )
    assert layers["status"] == "not_evaluated"
    assert layers["legacy_cluster_article"]["false_merge_rate"] is None


def test_synthetic_dry_run_preserves_gold_denominators_and_null_safe(db):
    with session_scope() as session:
        metas, gold = build_synthetic_evaluation_corpus(session, target=200)
        before_e = session.scalar(select(func.count()).select_from(Event)) or 0
        before_l = session.scalar(select(func.count()).select_from(EventArticle)) or 0
        strata = {m.article_id: m.strata for m in metas}
        report = run_dry_run_evaluation(
            session,
            article_ids=[m.article_id for m in metas],
            gold_pairs=gold,
            strata_map=strata,
            source="synthetic_corpus",
        )
        after_e = session.scalar(select(func.count()).select_from(Event)) or 0
        after_l = session.scalar(select(func.count()).select_from(EventArticle)) or 0

        assert after_e == before_e
        assert after_l == before_l
        assert report["llm_usage"]["llm_calls"] == 0
        assert report["production_mutations"] is False

        m = report["metrics"]
        # Alias retained + documented coverage metric.
        assert "event_linking_rate" in m
        cov = m["multi_article_link_coverage"]
        assert cov["name"] == "multi_article_link_coverage"
        assert "NOT precision" in cov["definition"]
        assert cov["numerator"] is not None
        assert cov["denominator"] is not None

        legacy = m["linking_precision_manual"]
        assert legacy["sample_size_pairs"] == len(gold)
        # Original gold denominators preserved (all synthetic gold pairs scored).
        assert legacy["tp"] + legacy["fn"] == sum(1 for g in gold if g.should_link)
        assert legacy["tn"] + legacy["fp"] == sum(1 for g in gold if not g.should_link)
        # Rates null-safe when denom missing (never coerced 0 for empty predicted).
        if legacy["precision_denominator"] is None:
            assert legacy["linking_precision"] is None
            assert legacy["false_merge_rate"] is None

        layers = m["linking_layers"]
        assert layers["gold_pair_count"] == len(gold)
        assert "candidate_retrieval" in layers["layers"]
        assert "pairwise_conditional_on_retrieval" in layers["layers"]
        assert "cluster_article" in layers["layers"]
        assert layers["layers"]["cluster_facet"]["status"] == "not_evaluated"
        # Flat metrics all carry num/denom/source/definition.
        for row in layers["metrics"]:
            assert "numerator" in row
            assert "denominator" in row
            assert "source" in row
            assert "definition" in row
            assert row["status"] in {"evaluated", "not_evaluated", "insufficient_sample"}
