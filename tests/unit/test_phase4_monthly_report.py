"""Phase 4 tests: 9-chapter Monthly Report alignment, attention-landscape extensions, judgment review."""

from __future__ import annotations

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from gni.core.contracts import ReportPackageContract
from gni.infrastructure.models import Base, ReportJudgmentLedger
from gni.reports.judgment_ledger import (
    build_judgment_review,
    extract_issued_judgments,
    record_issued_judgments,
    verify_due_judgments,
)
from gni.reports.monthly import build_monthly_report
from gni.reports.package_composer import MONTHLY_CHAPTER_DEFS, render_report_package_markdown
from gni.reports.validate import validate_monthly_report
from tests.unit.test_phase5_assessment_engine import _seed_monitoring_corpus


@pytest.fixture
def db_session() -> Session:
    engine = create_engine("sqlite:///:memory:", future=True)
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    with SessionLocal() as session:
        yield session


def test_monthly_nine_chapters_and_markdown(db_session: Session) -> None:
    meta = _seed_monitoring_corpus(db_session)
    payload = build_monthly_report(db_session, end_day=meta["day"], persist_snapshot=False, analyze=False)

    pkg = ReportPackageContract.model_validate(payload["report_package"])
    expected_ids = [ch_id for ch_id, _, _ in MONTHLY_CHAPTER_DEFS]
    assert [s.section_id for s in pkg.sections] == expected_ids
    assert len(expected_ids) == 10
    titles = [s.title for s in pkg.sections]
    assert titles[0].startswith("1. Executive Strategic Assessment")
    assert titles[8].startswith("9. Next Month Watchlist")
    assert titles[9].startswith("10. Methodology & Limitations")

    md = render_report_package_markdown(pkg)
    assert "9. Next Month Watchlist" in md
    assert "10. Methodology & Limitations" in md


def test_monthly_attention_extensions_and_validation(db_session: Session) -> None:
    meta = _seed_monitoring_corpus(db_session)
    payload = build_monthly_report(db_session, end_day=meta["day"], persist_snapshot=False, analyze=False)
    sections = payload["sections"]

    conc = sections["source_concentration"]
    assert conc["total_articles"] == payload["article_count"]
    assert 0.0 <= conc["top1_share_pct"] <= conc["top3_share_pct"] <= 100.0 + 1e-6

    assert isinstance(sections["topic_share_change"], list)
    assert isinstance(sections["new_countries"], list)
    assert "mom_growth_pct" in sections["summary"]["kpis"]

    checks = {c["name"]: c["ok"] for c in validate_monthly_report(payload)["checks"]}
    assert checks.get("section_source_concentration") is True
    assert checks.get("source_concentration_bounds", True) is True


# ---------------------------------------------------------------------------
# Judgment ledger (deterministic follow-up verification)
# ---------------------------------------------------------------------------



def _issue_payload(signals: list[dict], us_this: int, us_prev: int, topic_id: str = "semiconductors_export_controls") -> dict:
    return {
        "assessments": {"outlook_assessment": {"details": {"outlook_signals": signals}}},
        "sections": {
            "country_profiles": [
                {"country_id": "US", "article_count": us_this, "prev_month_count": us_prev},
                {"country_id": "IN", "article_count": 7, "prev_month_count": 7},
            ],
            "topic_trends": [{"topic": topic_id, "this_month": 4, "last_month": 2}],
        },
    }


def _signal(text: str, state: str, obj: str = "") -> dict:
    return {"signal": text, "observation_object": obj or text, "signal_state": state, "expected_time": "下月"}


def test_extract_maps_subject_direction_and_unconfirmed() -> None:
    payload = _issue_payload(
        [
            _signal("美国对华报道量继续攀升", "intensifying", "US coverage"),
            _signal("半导体出口管制议题或将降温", "unconfirmed", "semiconductors_export_controls"),
            _signal("全球舆论将发生转向", "new", "global opinion"),
        ],
        us_this=12,
        us_prev=8,
    )
    rows = {r["claim"]: r for r in extract_issued_judgments(payload)}
    us = rows["美国对华报道量继续攀升"]
    assert (us["subject_kind"], us["subject_id"], us["expected_direction"]) == ("country", "US", "up")
    assert (us["baseline_value"], us["baseline_prev"]) == (12, 8)
    unconf = rows["半导体出口管制议题或将降温"]
    assert unconf["subject_id"] == "semiconductors_export_controls" and unconf["expected_direction"] is None
    no_subject = rows["全球舆论将发生转向"]
    assert no_subject["subject_id"] is None and no_subject["expected_direction"] is None


@pytest.fixture
def ledger_session(db_session: Session) -> Session:
    return db_session


def test_issue_then_verify_next_period_verdicts(ledger_session: Session) -> None:
    issued_payload = _issue_payload(
        [
            _signal("美国对华报道量继续攀升", "intensifying", "US coverage"),
            _signal("美国报道将回落", "weakening", "US coverage 2"),
            _signal("印度报道将持续", "persistent", "IN coverage"),
            _signal("美国趋势将反转", "reversal", "US trend"),
        ],
        us_this=10,
        us_prev=8,
    )
    # Distinct claims => distinct ids; subject IN also tested via persistence
    issued_payload["sections"]["country_profiles"][1] = {"country_id": "IN", "article_count": 10, "prev_month_count": 10}
    record_issued_judgments(
        ledger_session, report_type="monthly", period="2026-10", period_end_date="2026-11-01", payload=issued_payload
    )
    ledger_session.commit()

    # Next period (Nov): US up to 15 (intensifying supported), IN 11 (persist within 20% supported),
    # US weakening -> up, so "down" refuted, reversal: prior +2, now +5 => refuted (same sign)
    next_payload = {
        "assessments": {},
        "sections": {
            "country_profiles": [
                {"country_id": "US", "article_count": 15, "prev_month_count": 10},
                {"country_id": "IN", "article_count": 11, "prev_month_count": 10},
            ],
            "topic_trends": [],
        },
    }
    results = verify_due_judgments(
        ledger_session,
        report_type="monthly",
        period="2026-11",
        period_start_date="2026-11-01",
        payload=next_payload,
    )
    by_claim = {
        r.claim: r
        for r in ledger_session.scalars(
            select(ReportJudgmentLedger).where(ReportJudgmentLedger.verified_period == "2026-11")
        ).all()
    }
    assert len(results) == 4
    assert by_claim["美国对华报道量继续攀升"].status == "supported"
    assert by_claim["美国报道将回落"].status == "refuted"
    assert by_claim["美国报道将回落"].error_reason == "direction_opposite"
    assert by_claim["印度报道将持续"].status == "supported"
    assert by_claim["美国趋势将反转"].status == "refuted"
    assert by_claim["美国趋势将反转"].error_reason == "trend_not_reversed"


def test_skipped_next_period_closed_as_unverifiable(ledger_session: Session) -> None:
    record_issued_judgments(
        ledger_session,
        report_type="monthly",
        period="2026-09",
        period_end_date="2026-10-01",
        payload=_issue_payload([_signal("美国报道将上升", "new", "US")], us_this=5, us_prev=3),
    )
    ledger_session.commit()
    verify_due_judgments(
        ledger_session,
        report_type="monthly",
        period="2026-12",
        period_start_date="2026-12-01",
        payload={"sections": {}},
    )
    row = ledger_session.scalars(select(ReportJudgmentLedger)).one()
    assert row.status == "unverifiable"
    assert row.error_reason == "next_period_not_generated"


def test_record_is_idempotent_and_review_is_read_only(ledger_session: Session) -> None:
    payload = _issue_payload([_signal("美国报道将上升", "new", "US")], us_this=5, us_prev=3)
    record_issued_judgments(ledger_session, report_type="monthly", period="2026-10", period_end_date="2026-11-01", payload=payload)
    record_issued_judgments(ledger_session, report_type="monthly", period="2026-10", period_end_date="2026-11-01", payload=payload)
    ledger_session.commit()
    assert len(ledger_session.scalars(select(ReportJudgmentLedger)).all()) == 1

    review = build_judgment_review(ledger_session, report_type="monthly", period="2026-10")
    assert review["pending_count"] == 1
    assert set(review["verified_counts"]) == {"supported", "revised", "refuted", "unverifiable"}


def test_monthly_get_path_is_read_only_and_exposes_review(db_session: Session) -> None:
    meta = _seed_monitoring_corpus(db_session)
    payload = build_monthly_report(db_session, end_day=meta["day"], persist_snapshot=False, analyze=False)
    review = payload["sections"]["judgment_review"]
    assert {"verified_in_period", "issued_in_period", "verified_counts", "pending_count"} <= set(review)
    assert db_session.scalars(select(ReportJudgmentLedger)).all() == []
