"""Phase 5 regression tests: split_event router kwargs and narrative fallback mapping."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, delete, select
from sqlalchemy.orm import Session, sessionmaker

from gni.core.contracts import EvidenceSpanRef, NarrativeIntelligenceContract
from gni.infrastructure.models import (
    Article,
    Base,
    Event,
    EventArticle,
    EventNarrativeEvidence,
    NarrativeCluster,
)
from tests.unit.test_phase5_assessment_engine import _seed_monitoring_corpus


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as session:
        yield session


def test_split_event_route_maps_arguments_and_moves_articles(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    """POST /api/events/{id}/split must call split_event with its real keyword names (regression)."""
    db_file = tmp_path / f"gni_p5_split_{uuid4().hex}.db"
    monkeypatch.setenv("GNI_DATABASE_URL", f"sqlite:///{db_file}")
    from gni.core.config import get_settings
    from gni.infrastructure.db import ensure_schema, reset_engine, session_scope

    get_settings.cache_clear()
    reset_engine()
    ensure_schema()

    with session_scope() as s:
        _seed_monitoring_corpus(s)
        articles = list(s.scalars(select(Article)).all())
        assert len(articles) >= 2
        ev_id = str(uuid4())
        s.add(Event(id=ev_id, title="Source event", status="proto"))
        for a in articles:
            s.add(EventArticle(id=str(uuid4()), event_id=ev_id, article_id=a.id, relation="covers"))
        s.flush()
        moved_id = articles[0].id

    from gni.api.app import app

    client = TestClient(app)
    resp = client.post(
        f"/api/events/{ev_id}/split",
        json={"article_ids": [moved_id], "new_title": "Split off"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body.get("source_event_id") == ev_id
    assert body.get("articles_moved") == 1
    assert body.get("new_event_id")

    with session_scope() as s:
        remaining = {lk.article_id for lk in s.scalars(select(EventArticle).where(EventArticle.event_id == ev_id)).all()}
        assert moved_id not in remaining


def test_narrative_fallback_maps_contract_fields(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """Deterministic narrative fallback must read NarrativeIntelligenceContract fields (regression)."""
    from gni.api.routers import narratives as nr

    _seed_monitoring_corpus(db_session)
    # Force the deterministic fallback branch: no persisted NarrativeCluster rows.
    db_session.execute(delete(EventNarrativeEvidence))
    db_session.execute(delete(NarrativeCluster))
    db_session.flush()
    articles = list(db_session.scalars(select(Article)).all())
    a_ids = [a.id for a in articles][:2]
    assert len(a_ids) == 2

    monkeypatch.setattr(
        nr,
        "extract_article_narratives",
        lambda structured: [{"claim": "supply chain tension", "frame": "economic_risk"}],
    )

    def _fake_cluster(_inputs):
        supporting = [
            EvidenceSpanRef(evidence_id="e1", article_id=a_ids[0], text_span="quote one", supports_claim="c"),
        ]
        counter = [
            EvidenceSpanRef(evidence_id="e2", article_id=a_ids[1], text_span="quote two", supports_claim="c"),
        ]
        return [
            NarrativeIntelligenceContract(
                narrative_cluster_id="nc_fake_0",
                canonical_frame="economic_risk",
                canonical_claim="supply chain tension",
                related_articles=a_ids,
                related_countries=["US"],
                supporting_evidence=supporting,
                counter_evidence=counter,
                trend_status="emerging",
                confidence=0.6,
            )
        ]

    monkeypatch.setattr(nr, "cluster_narratives", _fake_cluster)
    items, _meta = nr._collect_narratives(db_session, days=3650)
    assert items, "fallback branch should produce at least one narrative"
    item = items[0]
    assert item["narrative_id"] == "nc_fake_0"
    assert item["main_frame"] == "economic_risk"
    assert item["core_claim"] == "supply chain tension"
    assert item["article_count"] == 2
    assert item["supporting_evidence"][0]["article_id"] == a_ids[0]
    assert item["supporting_evidence"][0]["quote"] == "quote one"
    assert item["counter_evidence"][0]["article_id"] == a_ids[1]
    assert item["source"] == "deterministic_cluster"
