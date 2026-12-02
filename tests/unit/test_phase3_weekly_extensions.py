"""Phase 3 tests: deterministic weekly extensions (event stages, source concentration, topic share, matrix)."""

from __future__ import annotations

from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from gni.infrastructure.models import Article, Base, Event, EventArticle
from gni.reports.weekly import EVENT_ANALYSIS_STAGES, _classify_event_stage, build_weekly_report
from tests.unit.test_phase5_assessment_engine import _seed_monitoring_corpus


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as session:
        yield session


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({"this_week": 0, "prev_week": 0, "first_seen_this_week": False, "new_countries": 0}, "Dormant"),
        ({"this_week": 0, "prev_week": 4, "first_seen_this_week": False, "new_countries": 0}, "Declining"),
        ({"this_week": 3, "prev_week": 0, "first_seen_this_week": True, "new_countries": 2}, "Emerging"),
        ({"this_week": 4, "prev_week": 3, "first_seen_this_week": False, "new_countries": 1}, "Spreading"),
        ({"this_week": 6, "prev_week": 2, "first_seen_this_week": False, "new_countries": 0}, "Peak"),
        ({"this_week": 2, "prev_week": 5, "first_seen_this_week": False, "new_countries": 0}, "Declining"),
        ({"this_week": 3, "prev_week": 3, "first_seen_this_week": False, "new_countries": 0}, "Sustained"),
        ({"this_week": 1, "prev_week": 1, "first_seen_this_week": False, "new_countries": 0}, "Unknown"),
    ],
)
def test_classify_event_stage_rules(kwargs: dict, expected: str) -> None:
    assert _classify_event_stage(**kwargs) == expected
    assert expected in EVENT_ANALYSIS_STAGES


def test_event_stage_end_to_end_emerging(db_session: Session, monkeypatch: pytest.MonkeyPatch) -> None:
    """An event first seen inside the week and linked to in-week articles is classified Emerging."""
    meta = _seed_monitoring_corpus(db_session)
    articles = list(db_session.scalars(select(Article)).all())
    ev_id = str(uuid4())
    db_session.add(Event(id=ev_id, title="Weekly test event", status="active"))
    for a in articles:
        db_session.add(EventArticle(id=str(uuid4()), event_id=ev_id, article_id=a.id, relation="covers"))
    db_session.flush()

    first_seen = f"{meta['day']}T12:00:00+08:00"
    monkeypatch.setattr(
        "gni.reports.weekly.list_events",
        lambda *_a, **_k: [
            {
                "id": ev_id,
                "title": "Weekly test event",
                "status": "active",
                "first_seen_at": first_seen,
                "importance_score": 0.5,
                "article_count": len(articles),
            }
        ],
    )
    payload = build_weekly_report(db_session, end_day=meta["day"], persist_snapshot=False, analyze=False)
    majors = payload["sections"]["major_events"]
    assert len(majors) == 1
    assert majors[0]["analysis_stage"] == "Emerging"
    assert payload["sections"]["event_evolution"][0]["analysis_stage"] == "Emerging"


def test_weekly_package_chapters_markdown_and_validation(db_session: Session) -> None:
    from gni.core.contracts import ReportPackageContract
    from gni.reports.package_composer import WEEKLY_CHAPTER_DEFS, render_report_package_markdown

    meta = _seed_monitoring_corpus(db_session)
    payload = build_weekly_report(db_session, end_day=meta["day"], persist_snapshot=False, analyze=False)

    pkg = ReportPackageContract.model_validate(payload["report_package"])
    assert [s.section_id for s in pkg.sections] == [ch_id for ch_id, _, _ in WEEKLY_CHAPTER_DEFS]
    titles = [s.title for s in pkg.sections]
    assert titles[0].startswith("1. Executive Summary")
    assert any(t.startswith("7. Research Implications") for t in titles)
    assert titles[-1].startswith("9. Methodology & Limitations")

    md = render_report_package_markdown(pkg)
    assert "7. Research Implications" in md
    assert "9. Methodology & Limitations" in md

    checks = {c["name"]: c["ok"] for c in payload["validation"]["checks"]}
    assert checks.get("event_stage_valid") is True
    assert checks.get("section_source_concentration") is True


def test_weekly_extensions_present_and_consistent(db_session: Session) -> None:
    meta = _seed_monitoring_corpus(db_session)
    payload = build_weekly_report(
        db_session,
        end_day=meta["day"],
        persist_snapshot=False,
        analyze=False,
    )
    assert payload["article_count"] > 0
    sections = payload["sections"]

    conc = sections["source_concentration"]
    assert conc["total_articles"] == payload["article_count"]
    assert 0.0 <= conc["top1_share_pct"] <= conc["top3_share_pct"] <= 100.0 + 1e-6
    assert conc["unique_sources"] >= 1
    assert len(conc["top_sources"]) <= 5

    assert isinstance(sections["new_countries"], list)
    assert sections["event_stage_legend"] == list(EVENT_ANALYSIS_STAGES)

    shares = sections["topic_share_change"]
    for row in shares:
        assert row["delta_pp"] == pytest.approx(row["share_this_pct"] - row["share_last_pct"], abs=0.11)

    matrix = sections["country_issue_matrix"]
    assert "by_country" in matrix and "note" in matrix

    for ev in sections["event_evolution"]:
        assert ev["analysis_stage"] in EVENT_ANALYSIS_STAGES
    for ev in sections["major_events"]:
        assert ev["analysis_stage"] in EVENT_ANALYSIS_STAGES
