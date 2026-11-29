"""Canonical Assessment Layer Tests: differentiated prompts, 3-layer validator, caching, retry & API routes."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from gni.analysis.deepseek import LLMCallResult
from gni.infrastructure.models import Article, ArticleAnalysis, Base, Country, Organization, Source
from gni.reports.daily import build_daily_report
from gni.reports.monthly import build_monthly_report
from gni.reports.narrative.assessment import (
    ASSESSMENT_TASK_SPECS,
    effective_prompt_version,
)
from gni.reports.narrative.assessment_validator import (
    EvidenceRef,
    NarrativeTaskOutput,
    validate_task_output,
)
from gni.reports.narrative.evidence import EvidenceBundle
from gni.reports.weekly import build_weekly_report


def test_prompts_differentiated_across_daily_weekly_monthly() -> None:
    """Every canonical task has distinct prompt_version namespaces across daily, weekly, and monthly."""
    for spec in ASSESSMENT_TASK_SPECS.values():
        pv_d = effective_prompt_version(spec, "daily")
        pv_w = effective_prompt_version(spec, "weekly")
        pv_m = effective_prompt_version(spec, "monthly")
        assert len({pv_d, pv_w, pv_m}) == 3


def test_three_layer_validator_numeric_evidence_reasoning() -> None:
    bundle = EvidenceBundle(
        report_type="daily",
        period="2026-11-26",
        period_start="2026-11-26T00:00:00+08:00",
        period_end="2026-11-27T00:00:00+08:00",
        statistical={"global": {"article_count": 10}},
        events=[],
        articles=[],
        historical={},
        alerts=[],
        evidence_hash="h1",
        global_article_count=10,
        allowed_article_ids={"art-1"},
        allowed_event_ids={"ev-1"},
        allowed_metric_ids={"metric:GLOBAL:ALL"},
        allowed_numbers={"10", "50", "50.0"},
    )
    out = NarrativeTaskOutput.model_validate(
        {
            "task_type": "overall_situation_assessment",
            "summary": "监测显示共 10 篇涉华报道，综合舆情指数升至 99。",
            "findings": [
                {
                    "title": "坏事实",
                    "conclusion": "报道量上升说明立场恶化，代表全民民意。",
                    "classification": "Fact",
                    "evidence_refs": [{"type": "article", "ref_id": "fake-id"}],
                    "confidence": "high",
                },
                {
                    "title": "好事实",
                    "conclusion": "监测窗口内共 10 篇报道。",
                    "classification": "Fact",
                    "evidence_refs": [{"type": "article", "ref_id": "art-1"}],
                    "confidence": "high",
                },
            ],
        }
    )
    validated, vres = validate_task_output(out, bundle)
    assert not vres["ok"]
    assert len(validated.findings) >= 1


def test_evidence_ref_string_shorthand_coercion() -> None:
    ref = EvidenceRef.model_validate("article:art-123")
    assert ref.type == "article"
    assert ref.ref_id == "art-123"
    mref = EvidenceRef.model_validate("metric:GLOBAL:ALL")
    assert mref.type == "metric"
    assert mref.ref_id == "metric:GLOBAL:ALL"


def test_api_reports_get_and_analyze_route(tmp_path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_file = tmp_path / f"gni_nar_{uuid4().hex}.db"
    monkeypatch.setenv("GNI_DATABASE_URL", f"sqlite:///{db_file}")
    from gni.core.config import get_settings
    from gni.infrastructure.db import ensure_schema, reset_engine, session_scope

    get_settings.cache_clear()
    reset_engine()
    ensure_schema()

    with session_scope() as session:
        session.add(Country(id="US", code="US", name="United States"))
        session.add(Organization(id="o1", country_id="US", name="Org"))
        session.add(Source(id="s1", organization_id="o1", country_id="US", name="Wire", source_type="media"))
        session.add(
            Article(
                id="a1",
                source_id="s1",
                url="https://e.com/1",
                canonical_url="https://e.com/1",
                title="China trade brief",
                china_relevance_level="core",
                published_at=datetime(2026, 11, 26, 4, 0, tzinfo=timezone.utc),
            )
        )
        session.commit()

    from gni.api.app import app

    client = TestClient(app)
    for url in (
        "/api/reports/daily?date=2026-11-26",
        "/api/reports/weekly?end=2026-11-26",
        "/api/reports/monthly?month=2026-11",
    ):
        resp = client.get(url)
        assert resp.status_code == 200
        body = resp.json()
        assert "assessments" in body
        assert "assessments_meta" in body
        assert "report_package" in body
        assert "quality_gate" in body
        assert "intelligence" not in body


def test_unified_research_finding_schema_six_types_and_bounded_domains() -> None:
    """Verify 6 information_types, backward-compatible classification sync, and 9 bounded domains."""
    out = NarrativeTaskOutput.model_validate(
        {
            "task_type": "overall_situation_assessment",
            "summary": "当期样本观察摘要",
            "findings": [
                {
                    "title": "关税报道转述",
                    "conclusion": "某媒体称拟调整新能源汽车关税",
                    "information_type": "reported_claim",
                    "importance": "high",
                    "observation": "当日新增 10 篇涉华贸易报道",
                    "context": {"baseline": "7日均值 5 篇", "historical_comparison": "高于近7日均值"},
                    "interpretation": {
                        "description": "受拟议关税消息驱动",
                        "alternative_explanations": ["可能为短期媒体议程集中"],
                    },
                    "research_relevance": {
                        "domains": ["国际贸易", "Supply Chain", "UnboundedRandomDomain"],
                        "relevance_explanation": "涉及汽车跨境贸易与供应链",
                        "transmission_channels": ["关税预期 -> 进口成本与贸易流向变化"],
                    },
                    "confidence": "medium",
                    "confidence_basis": ["多国 3 家媒体独立报道"],
                    "watch_items": ["关注正式政策文件是否发布"],
                },
                {
                    "title": "展望判断",
                    "conclusion": "若后续正式法案落地，相关关注可能持续",
                    "information_type": "forecast",
                    "confidence": "unassessed",
                },
            ],
        }
    )
    f0, f1 = out.findings[0], out.findings[1]
    assert f0.finding_id.startswith("fnd_")
    assert f0.information_type == "reported_claim"
    assert f0.classification == "Inference"
    assert f0.importance == "high"
    assert f0.observation is not None and "10" in f0.observation.description
    assert f0.research_relevance is not None
    assert f0.research_relevance.domains == ["Trade", "Supply Chain"]
    assert f1.information_type == "forecast"
    assert f1.classification == "Outlook"
    assert f1.confidence == "unassessed"


def test_assessment_aliases_projection_and_false_positive_needs_review_fix() -> None:
    """Verify topic_deep_dives/country_comparisons/narrative_shifts are preserved, evidence_id & excerpt numbers don't trigger needs_review, and Forecast does not pollute hypotheses."""
    from gni.core.contracts import EvidencePackageContract
    from gni.reports.narrative.assessment import to_unified_assessment_result

    bundle = EvidenceBundle(
        report_type="daily",
        period="2026-11-26",
        period_start="2026-11-26T00:00:00+08:00",
        period_end="2026-11-27T00:00:00+08:00",
        statistical={"global": {"article_count": 12}},
        events=[{"event_id": "ev-1", "title": "Tariff talks"}],
        articles=[],
        historical={},
        alerts=[],
        evidence_hash="h2",
        global_article_count=12,
        allowed_article_ids={"art-1", "art-2"},
        allowed_event_ids={"ev-1"},
        allowed_metric_ids={"metric:GLOBAL:ALL"},
        allowed_numbers={"12", "25", "25.0"},
        article_url_map={"art-1": "https://example.com/1"},
        evidence_id_to_article_id={"art1_ev_0": "art-1"},
        allowed_narrative_ids={"nar-1"},
    )
    out = NarrativeTaskOutput.model_validate(
        {
            "task_type": "topic_analysis",
            "summary": "当期共 12 篇涉华报道提及 25% 关税议题。",
            "findings": [
                {
                    "title": "贸易议题升温",
                    "conclusion": "当期 12 篇报道中多家媒体聚焦 25% 关税讨论。",
                    "information_type": "observation",
                    "evidence_refs": [
                        {"type": "article", "ref_id": "art1_ev_0", "label": "引文证据"},
                        {"type": "metric", "ref_id": "metric:GLOBAL:ALL", "label": "全球统计"},
                    ],
                    "counter_evidence": [{"type": "article", "ref_id": "art-2", "label": "中性报道"}],
                    "confidence": "high",
                    "confidence_basis": ["2 个独立来源印证"],
                },
                {
                    "title": "条件展望不应混入假设",
                    "conclusion": "若谈判推进，关注度可能维持高位。",
                    "information_type": "forecast",
                    "evidence_refs": [{"type": "article", "ref_id": "art-1"}],
                    "confidence": "medium",
                },
            ],
            "topic_deep_dives": [
                {
                    "topic_id": "trade_tariff",
                    "topic_name": "贸易与关税",
                    "trend_interpretation": "当期报道数 12 篇",
                    "evidence_refs": [{"type": "article", "ref_id": "art1_ev_0"}],
                }
            ],
            "country_comparisons": [
                {
                    "country_id": "US",
                    "focus_topics": ["贸易与关税"],
                    "attitude_summary": "偏谨慎",
                    "evidence_refs": [{"type": "article", "ref_id": "art-1"}],
                }
            ],
            "narrative_shifts": [
                {
                    "narrative_theme": "供应链去风险",
                    "direction": "emerging",
                    "countries": ["US", "DE"],
                    "summary": "多国媒体讨论 25% 关税相关供应链议题。",
                    "evidence_refs": [{"type": "alert", "ref_id": "nar-1"}],
                }
            ],
        }
    )
    validated, vres = validate_task_output(out, bundle)
    assert vres["ok"] is True
    assert vres["needs_review"] is False
    assert validated.status == "completed"
    # evidence_id cleanly mapped back to real article_id
    assert validated.findings[0].evidence_refs[0].ref_id == "art-1"
    assert len(validated.topic_trends) == 1
    assert len(validated.cross_country) == 1
    assert len(validated.narrative_shifts) == 1

    pkg = EvidencePackageContract(package_id="p1", task_type="topic_analysis", coverage={"global_article_count": 12})
    res = to_unified_assessment_result(
        task_type="topic_analysis",
        validated=validated,
        evidence_package=pkg,
        validation_result=vres,
        status=validated.status,
        model_version="test",
        prompt_version="assess_topic_v2.1",
    )
    assert len(res.details.get("topic_deep_dives") or []) == 1
    assert len(res.details.get("cross_country_comparisons") or []) == 1
    assert len(res.details.get("narrative_shifts") or []) == 1
    # Forecast finding goes to watch_items, NOT hypotheses
    assert len(res.hypotheses) == 0
    assert any(w.get("kind") == "forecast_finding" for w in res.watch_items)


def test_validator_new_epistemic_guards_and_dedup() -> None:
    """Verify reported_claim_as_fact, policy_not_enacted, economic_impact, high-confidence downgrade, and dedup."""
    bundle = EvidenceBundle(
        report_type="daily",
        period="2026-11-26",
        period_start="2026-11-26T00:00:00+08:00",
        period_end="2026-11-27T00:00:00+08:00",
        statistical={"global": {"article_count": 10}},
        events=[{"event_id": "ev-1", "title": "Event 1"}],
        articles=[],
        historical={},
        alerts=[],
        evidence_hash="h3",
        global_article_count=10,
        allowed_article_ids={"art-1"},
        allowed_event_ids={"ev-1"},
        allowed_metric_ids={"metric:GLOBAL:ALL"},
        allowed_numbers={"10"},
    )
    out = NarrativeTaskOutput.model_validate(
        {
            "task_type": "overall_situation_assessment",
            "summary": "当期监测共 10 篇报道。",
            "findings": [
                {
                    "title": "媒体转述误标为事实",
                    "conclusion": "据路透报道，官员表示拟出台新限制；官员表态证明政策已正式生效。",
                    "information_type": "fact",
                    "evidence_refs": [{"type": "article", "ref_id": "art-1"}],
                    "counter_evidence": [{"type": "article", "ref_id": "fake-counter"}],
                    "confidence": "high",
                },
                {
                    "title": "媒体转述误标为事实",
                    "conclusion": "重复判断应被去重。",
                    "information_type": "interpretation",
                    "evidence_refs": [{"type": "article", "ref_id": "art-1"}],
                },
                {
                    "title": "经济影响越界",
                    "conclusion": "负面报道增加将必然导致企业利润下滑。",
                    "information_type": "interpretation",
                    "evidence_refs": [{"type": "article", "ref_id": "art-1"}],
                    "confidence": "high",
                },
            ],
            "event_interpretations": [
                {"event_id": "ev-1", "title": "Event 1", "what_happened": "进展 1"},
                {"event_id": "ev-1", "title": "Event 1", "what_happened": "重复事件"},
            ],
        }
    )
    validated, vres = validate_task_output(out, bundle)
    assert vres["needs_review"] is True
    # Duplicate finding and duplicate event deduplicated
    assert len(validated.findings) == 2
    assert len(validated.event_interpretations) == 1
    # First finding downgraded from fact -> reported_claim + high -> medium + fake counter stripped
    f0 = validated.findings[0]
    assert f0.information_type == "reported_claim"
    assert f0.classification == "Inference"
    assert f0.confidence == "medium"
    assert f0.counter_evidence == []
    joined = " | ".join(vres["reasoning_issues"] + vres["evidence_issues"])
    assert "reported_claim_as_fact" in joined
    assert "policy_not_enacted_overclaim" in joined
    assert "economic_impact_overclaim" in joined
    assert "fake-counter" in joined
