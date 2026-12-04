"""Phase C — dry-run evaluation: no production mutations + synthetic corpus metrics."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import func, select

from gni.core.config import get_settings
from gni.events.eval_dry_run import (
    build_synthetic_evaluation_corpus,
    export_evaluation_report,
    run_dry_run_evaluation,
)
from gni.events.service import rebuild_proto_events
from gni.infrastructure.db import ensure_schema, reset_engine, session_scope
from gni.infrastructure.models import ArticleEventCandidate, Event, EventArticle


@pytest.fixture()
def db(tmp_path, monkeypatch):
    db_path = tmp_path / "phase_c.sqlite"
    monkeypatch.setenv("GNI_DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    reset_engine()
    ensure_schema()
    yield
    reset_engine()
    get_settings.cache_clear()


def test_dry_run_rebuild_does_not_mutate_events(db):
    with session_scope() as session:
        metas, gold = build_synthetic_evaluation_corpus(session, target=120)
        before_e = session.scalar(select(func.count()).select_from(Event)) or 0
        before_l = session.scalar(select(func.count()).select_from(EventArticle)) or 0
        before_c = session.scalar(select(func.count()).select_from(ArticleEventCandidate)) or 0
        report = rebuild_proto_events(
            session,
            mode="deterministic",
            dry_run=True,
            eval_article_ids=[m.article_id for m in metas],
        )
        after_e = session.scalar(select(func.count()).select_from(Event)) or 0
        after_l = session.scalar(select(func.count()).select_from(EventArticle)) or 0
        after_c = session.scalar(select(func.count()).select_from(ArticleEventCandidate)) or 0
        assert report["dry_run"] is True
        assert report["production_mutations"] is False
        assert report["llm_usage"]["llm_calls"] == 0
        assert after_e == before_e
        assert after_l == before_l
        assert after_c == before_c
        assert gold  # corpus produced gold pairs


def test_synthetic_eval_reports_metrics_and_export(db, tmp_path):
    with session_scope() as session:
        metas, gold = build_synthetic_evaluation_corpus(session, target=200)
        strata = {m.article_id: m.strata for m in metas}
        report = run_dry_run_evaluation(
            session,
            article_ids=[m.article_id for m in metas],
            gold_pairs=gold,
            strata_map=strata,
            source="synthetic_corpus",
        )
        assert report["status"] == "ok"
        assert report["sample"]["article_count"] == 200
        m = report["metrics"]
        assert "candidate_extraction_coverage" in m
        assert "completeness_distribution" in m
        assert m["additional_llm_calls"] == 0
        assert m["additional_llm_tokens"] == 0
        assert m["linking_precision_manual"]["sample_size_pairs"] > 0
        jp = tmp_path / "eval.json"
        cp = tmp_path / "eval.csv"
        paths = export_evaluation_report(report, json_path=jp, csv_path=cp)
        assert Path(paths["json"]).exists()
        assert Path(paths["csv"]).exists()
