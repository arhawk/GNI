"""Canonical ReportPackage Composer, Visualization Builder, Snapshot Store & Markdown Renderer.

Single unified module aligned with docs/product_v2/02_REPORT_SPEC.md:
- Daily Intelligence Brief: 6 chapters + Methodology & Limitations (7 sections)
- Weekly Research: 8 chapters + Methodology & Limitations (9 sections)
- Monthly Strategic Review: 9 chapters + Methodology & Limitations (10 sections)
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from gni.core.contracts import (
    REPORT_PACKAGE_VERSION,
    ReportPackageContract,
    ReportSectionContract,
)
from gni.infrastructure.models import ReportSnapshot
from gni.metrics.definitions import METHODOLOGY_VERSION, TAXONOMY_V1_VERSION, V1_ANALYSIS_VERSION
from gni.reports.narrative.evidence import curate_finding_evidence

DAILY_CHAPTER_DEFS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("chapter_1_executive_judgment", "1. Executive Judgment", ("overall_situation_assessment",)),
    ("chapter_2_key_findings", "2. Key Findings", ("change_detection_assessment",)),
    ("chapter_3_reporting_overview", "3. Reporting Overview", ("topic_analysis", "country_comparison", "sentiment_stance_analysis")),
    ("chapter_4_major_developments", "4. Major Developments", ("event_analysis",)),
    ("chapter_5_emerging_signals", "5. Emerging Signals & Research Relevance", ("risk_signal_assessment", "narrative_analysis")),
    ("chapter_6_watchlist", "6. Watchlist", ("outlook_assessment",)),
    ("appendix", "7. Methodology & Limitations", ()),
)

WEEKLY_CHAPTER_DEFS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("chapter_1_executive_summary", "1. Executive Summary", ("overall_situation_assessment",)),
    ("chapter_2_weekly_changes", "2. Weekly Changes", ("change_detection_assessment",)),
    ("chapter_3_major_event_evolution", "3. Major Event Evolution", ("event_analysis",)),
    ("chapter_4_country_media_framing", "4. Country & Media Framing", ("country_comparison",)),
    ("chapter_5_topic_narrative_dynamics", "5. Topic and Narrative Dynamics", ("topic_analysis", "narrative_analysis")),
    ("chapter_6_sentiment_stance", "6. Sentiment & Stance", ("sentiment_stance_analysis",)),
    ("chapter_7_research_implications", "7. Research Implications", ("risk_signal_assessment",)),
    ("chapter_8_next_week_watchlist", "8. Next Week Watchlist", ("outlook_assessment",)),
    ("appendix", "9. Methodology & Limitations", ()),
)

MONTHLY_CHAPTER_DEFS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("chapter_1_executive_strategic_assessment", "1. Executive Strategic Assessment", ("overall_situation_assessment",)),
    ("chapter_2_monthly_overview", "2. Monthly Overview", ("change_detection_assessment",)),
    ("chapter_3_structural_topic_dynamics", "3. Structural Topic Dynamics", ("topic_analysis",)),
    ("chapter_4_country_media_landscape", "4. Country & Media Landscape", ("country_comparison",)),
    ("chapter_5_major_events_review", "5. Major Events Review", ("event_analysis",)),
    ("chapter_6_narrative_evolution", "6. Narrative Evolution", ("narrative_analysis",)),
    ("chapter_7_sentiment_stance_dynamics", "7. Sentiment & Stance Dynamics", ("sentiment_stance_analysis",)),
    ("chapter_8_strategic_research_implications", "8. Strategic Research Implications", ("risk_signal_assessment",)),
    ("chapter_9_next_month_watchlist", "9. Next Month Watchlist", ("outlook_assessment",)),
    ("appendix", "10. Methodology & Limitations", ()),
)

_CHAPTER_DEFS_BY_TYPE = {
    "daily": DAILY_CHAPTER_DEFS,
    "weekly": WEEKLY_CHAPTER_DEFS,
    "monthly": MONTHLY_CHAPTER_DEFS,
}


def extract_report_visualizations(payload: dict[str, Any]) -> dict[str, Any]:
    """Build deterministic visualization payloads from V1.0 stats and event times (actual, else proxy publish time)."""
    rt = str(payload.get("report_type") or "").lower().strip()
    sections = payload.get("sections") or {}
    v1 = sections.get("v1_stats") or {}
    g = v1.get("global") or {}

    trend_series: list[dict[str, Any]] = []
    if isinstance(sections.get("daily_volume_trend"), list) and sections["daily_volume_trend"]:
        for row in sections["daily_volume_trend"]:
            if isinstance(row, dict):
                trend_series.append(
                    {
                        "label": str(row.get("date") or row.get("day") or row.get("period") or row.get("label") or ""),
                        "article_count": int(row.get("articles") or row.get("article_count") or 0),
                    }
                )
    elif isinstance(sections.get("historical_v1_stats"), list):
        for row in sections["historical_v1_stats"]:
            if isinstance(row, dict):
                gl = (row.get("v1_stats") or {}).get("global") or {}
                cnt = row.get("article_count")
                if cnt is None:
                    cnt = gl.get("article_count") or 0
                trend_series.append(
                    {
                        "label": str(row.get("month") or row.get("label") or row.get("period") or ""),
                        "article_count": int(cnt),
                        "is_partial": bool(row.get("is_partial")),
                    }
                )

    by_country = v1.get("countries") or v1.get("by_country") or []
    country_bar = [
        {
            "country_code": str(c.get("scope_id") or c.get("country_code") or c.get("country") or ""),
            "country_name": str(c.get("label_zh") or c.get("country_name") or c.get("scope_id") or c.get("country_code") or ""),
            "article_count": int(c.get("article_count") or 0),
            "positive_count": int(c.get("positive_count") or 0),
            "neutral_count": int(c.get("neutral_count") or 0),
            "negative_count": int(c.get("negative_count") or 0),
            "unclassified_count": int(c.get("unclassified_count") or 0),
            "stance_coverage_rate": c.get("stance_coverage_rate"),
        }
        for c in by_country[:12]
        if isinstance(c, dict)
    ]

    by_topic = v1.get("topics") or v1.get("by_topic") or []
    prev_v1 = sections.get("v1_stats_prev") or sections.get("prev_v1_stats") or {}
    prev_topics = {
        str(t.get("scope_id") or t.get("topic") or t.get("name") or ""): int(t.get("article_count") or 0)
        for t in (prev_v1.get("topics") or prev_v1.get("by_topic") or [])
        if isinstance(t, dict)
    }
    topic_delta = [
        {
            "topic": str(t.get("label_zh") or t.get("scope_id") or t.get("topic") or t.get("name") or ""),
            "article_count": int(t.get("article_count") or 0),
            "prev_article_count": prev_topics.get(str(t.get("scope_id") or t.get("topic") or t.get("name") or ""), 0),
            "delta": int(t.get("article_count") or 0) - prev_topics.get(str(t.get("scope_id") or t.get("topic") or t.get("name") or ""), 0),
        }
        for t in by_topic[:10]
        if isinstance(t, dict)
    ]

    stance_stacked = {
        "article_count": int(g.get("article_count") or 0),
        "positive_count": int(g.get("positive_count") or 0),
        "neutral_count": int(g.get("neutral_count") or 0),
        "negative_count": int(g.get("negative_count") or 0),
        "unclassified_count": int(g.get("unclassified_count") or 0),
        "positive_rate": g.get("positive_rate"),
        "neutral_rate": g.get("neutral_rate"),
        "negative_rate": g.get("negative_rate"),
        "stance_coverage_rate": g.get("stance_coverage_rate"),
    }

    raw_events = (
        sections.get("major_events")
        or sections.get("top_events")
        or (sections.get("events") if isinstance(sections.get("events"), list) else [])
        or []
    )
    def _event_article_count(ev: dict[str, Any]) -> int:
        # daily.py stores event article counts in coverage.article_count; fall back to top-level keys
        cov = ev.get("coverage") if isinstance(ev.get("coverage"), dict) else {}
        return int(cov.get("article_count") or ev.get("article_count") or 0)

    def _event_countries(ev: dict[str, Any]) -> list[str]:
        cov = ev.get("coverage") if isinstance(ev.get("coverage"), dict) else {}
        return [str(c) for c in (cov.get("countries") or ev.get("countries") or [])]

    event_timeline = [
        {
            "event_id": str(ev.get("event_id") or ev.get("id") or ""),
            "title": str(ev.get("title") or ev.get("canonical_title") or ""),
            "event_time": ev.get("event_time"),
            "event_time_basis": ev.get("event_time_basis"),
            "article_count": _event_article_count(ev),
            "countries": _event_countries(ev),
        }
        for ev in raw_events[:10]
        if isinstance(ev, dict)
    ]

    result: dict[str, Any] = {
        "trend_line": {
            "type": "trend_line",
            "title": "涉华报道量趋势",
            "series": trend_series,
            "caption": "基于信源去重文章数（Article Count）与 published_at 统计。",
        },
        "country_bar": {
            "type": "country_bar",
            "title": "国家分布（按信源国家）",
            "items": country_bar,
            "caption": "按信源所属国家聚合；样本量 < 3 篇的国家标记为样本不足。",
        },
        "topic_delta": {
            "type": "topic_delta",
            "title": "议题分布与环比变化（跨议题允许重叠）",
            "items": topic_delta,
            "caption": "同一篇文章可归属多个议题，议题数之和不等于全球去重总量。",
        },
        "stance_stacked": {
            "type": "stance_stacked",
            "title": "涉华立场分布（Unclassified 不计入比例分母）",
            "data": stance_stacked,
            "caption": "正/中/负比例分母仅为已分类文章数，Unclassified 与 stance_coverage_rate 单独展示。",
        },
    }
    # Daily reports do not render an event timeline (removed by product decision).
    if rt != "daily":
        result["event_timeline"] = {
            "type": "event_timeline",
            "title": "重点事件时间线",
            "items": event_timeline,
            "caption": "事件时间优先取实际发生时间（actual）；缺失时以最早发布时间作为代理时间（proxy_published_at，Proxy Event Time）。",
        }
    return result


def _normalize_finding(
    raw: dict[str, Any],
    *,
    curated: dict[str, list[dict[str, Any]]],
    supporting_metrics: dict[str, Any],
) -> dict[str, Any]:
    title = str(raw.get("title") or raw.get("statement") or "关键发现").strip()[:160]
    summary = str(raw.get("finding_summary") or raw.get("conclusion") or raw.get("statement") or raw.get("summary") or "").strip()
    existing_refs = [r for r in (raw.get("evidence_refs") or []) if isinstance(r, dict)]
    refs = existing_refs[:3] if existing_refs else curated["evidence_refs"]
    counter = [c for c in (raw.get("counter_evidence") or []) if isinstance(c, dict)] or curated["counter_evidence"]
    interp_raw = raw.get("interpretation")
    interp_text = (
        str(interp_raw.get("description") or "")
        if isinstance(interp_raw, dict)
        else str(interp_raw or raw.get("reasoning") or "")
    )
    return {
        "finding_id": str(raw.get("finding_id") or ""),
        "title": title,
        "finding_summary": summary,
        "conclusion": summary,
        "importance": str(raw.get("importance") or "medium"),
        "classification": str(raw.get("classification") or "Inference"),
        "information_type": str(raw.get("information_type") or ""),
        "observation": raw.get("observation"),
        "context": raw.get("context"),
        "observed_change": str(raw.get("observed_change") or ""),
        "interpretation": interp_raw if isinstance(interp_raw, dict) else interp_text,
        "reasoning": str(raw.get("reasoning") or interp_text),
        "research_relevance": raw.get("research_relevance"),
        "why_it_matters": str(raw.get("why_it_matters") or ""),
        "evidence_refs": refs,
        "supporting_metrics": raw.get("supporting_metrics") or supporting_metrics,
        "counter_evidence": counter,
        "confidence": str(raw.get("confidence") or "medium"),
        "confidence_basis": list(raw.get("confidence_basis") or []),
        "limitations": list(raw.get("limitations") or []),
        "watch_items": list(raw.get("watch_items") or []),
        "needs_review": bool(raw.get("needs_review")),
        "validation_notes": list(raw.get("validation_notes") or []),
    }


def _build_executive_judgments(
    assessments: dict[str, Any],
    *,
    max_items: int = 5,
) -> list[dict[str, Any]]:
    """Select 3-5 deduplicated top research judgments for Executive Overview (never fabricates padding)."""
    priority_tasks = (
        "overall_situation_assessment",
        "change_detection_assessment",
        "event_analysis",
    )
    imp_rank = {"high": 0, "medium": 1, "low": 2}
    candidates: list[tuple[int, int, dict[str, Any]]] = []
    seen_keys: set[str] = set()

    for t_idx, task_key in enumerate(priority_tasks):
        task = assessments.get(task_key)
        if not isinstance(task, dict):
            continue
        for f in task.get("key_findings") or []:
            if not isinstance(f, dict):
                continue
            title = str(f.get("title") or "").strip()
            conclusion = str(f.get("conclusion") or f.get("finding_summary") or "").strip()
            if not title and not conclusion:
                continue
            dedup_key = str(f.get("finding_id") or title.lower()).strip()
            if dedup_key in seen_keys:
                continue
            seen_keys.add(dedup_key)
            imp = str(f.get("importance") or "medium").lower()
            obs = f.get("observation")
            ctx = f.get("context")
            key_fact = (
                str(obs.get("description") or "").strip()
                if isinstance(obs, dict)
                else ""
            ) or conclusion
            change_dir = (
                str(ctx.get("historical_comparison") or ctx.get("baseline") or "").strip()
                if isinstance(ctx, dict)
                else ""
            )
            candidates.append(
                (
                    imp_rank.get(imp, 1),
                    t_idx,
                    {
                        "finding_id": str(f.get("finding_id") or ""),
                        "title": title or conclusion[:60],
                        "conclusion": conclusion,
                        "key_fact": key_fact,
                        "change_direction": change_dir,
                        "importance": imp if imp in imp_rank else "medium",
                        "information_type": str(f.get("information_type") or ""),
                        "classification": str(f.get("classification") or "Inference"),
                        "research_relevance": f.get("research_relevance"),
                        "confidence": str(f.get("confidence") or "medium"),
                        "confidence_basis": list(f.get("confidence_basis") or []),
                        "evidence_refs": [r for r in (f.get("evidence_refs") or []) if isinstance(r, dict)][:3],
                        "source_task": task_key,
                    },
                )
            )

    candidates.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in candidates[:max_items]]


def _build_key_watchlist(
    assessments: dict[str, Any],
    *,
    max_items: int = 5,
) -> list[dict[str, Any]]:
    """Select 3-5 deduplicated watch items ordered by time certainty (confirmed_date -> expected_window -> undated)."""
    cert_rank = {"confirmed_date": 0, "expected_window": 1, "undated": 2}
    candidates: list[tuple[int, int, dict[str, Any]]] = []
    seen_keys: set[str] = set()

    for t_idx, task_key in enumerate(("outlook_assessment", "risk_signal_assessment")):
        task = assessments.get(task_key)
        if not isinstance(task, dict):
            continue
        details = task.get("details") if isinstance(task.get("details"), dict) else {}
        raw_items = list(details.get("outlook_signals") or []) + list(task.get("watch_items") or [])
        for idx, item in enumerate(raw_items):
            if not isinstance(item, dict):
                continue
            obj = str(item.get("observation_object") or item.get("title") or "").strip()
            sig = str(item.get("signal") or "").strip()
            if not obj and not sig:
                continue
            key = f"{obj.lower()}|{sig.lower()}"
            if key in seen_keys:
                continue
            seen_keys.add(key)
            tc = str(item.get("time_certainty") or "undated").strip().lower()
            if tc not in cert_rank:
                tc = "undated"
            candidates.append(
                (
                    cert_rank[tc],
                    t_idx * 100 + idx,
                    {
                        "id": f"watch:{task_key}:{idx}",
                        "observation_object": obj or sig,
                        "signal": sig,
                        "signal_state": str(item.get("signal_state") or "unconfirmed"),
                        "time_certainty": tc,
                        "expected_time": str(item.get("expected_time") or ""),
                        "potential_trigger": str(item.get("potential_trigger") or item.get("trigger_condition") or ""),
                        "invalidation_condition": str(item.get("invalidation_condition") or ""),
                        "alternative_scenario": str(
                            item.get("alternative_scenario") or item.get("alternative_explanation") or ""
                        ),
                        "research_relevance": item.get("research_relevance"),
                        "uncertainty": str(item.get("uncertainty") or ""),
                        "confidence": str(item.get("confidence") or "medium"),
                        "evidence_refs": [r for r in (item.get("evidence_refs") or []) if isinstance(r, dict)][:3],
                        "source_task": task_key,
                    },
                )
            )

    candidates.sort(key=lambda item: (item[0], item[1]))
    return [item[2] for item in candidates[:max_items]]


def _collect_pool_articles(session: Session | None, payload: dict[str, Any]) -> list[dict[str, Any]]:
    sections = payload.get("sections") or {}
    pool: list[dict[str, Any]] = []
    for key in ("representative_articles", "top_articles", "articles"):
        items = sections.get(key)
        if isinstance(items, list):
            pool.extend([a for a in items if isinstance(a, dict)])
    for ev_key in ("major_events", "top_events"):
        for ev in sections.get(ev_key) or []:
            if isinstance(ev, dict):
                for a in (
                    ev.get("articles")
                    or ev.get("representative_articles")
                    or ev.get("sample_articles")
                    or ev.get("evidence")
                    or []
                ):
                    if isinstance(a, dict):
                        pool.append({**a, "event_id": ev.get("event_id") or ev.get("id")})
    if not pool and session is not None:
        from gni.infrastructure.models import Article, Source

        p_start = payload.get("period_start")
        p_end = payload.get("period_end")
        try:
            dt_start = datetime.fromisoformat(str(p_start).replace("Z", "+00:00")) if p_start else None
            dt_end = datetime.fromisoformat(str(p_end).replace("Z", "+00:00")) if p_end else None
        except Exception:
            dt_start = dt_end = None
        if dt_start and dt_end:
            stmt = (
                select(Article, Source)
                .join(Source, Source.id == Article.source_id, isouter=True)
                .where(
                    Article.published_at >= dt_start.astimezone(timezone.utc),
                    Article.published_at < dt_end.astimezone(timezone.utc),
                    Article.china_relevance_level.in_(["core", "high", "medium"]),
                )
                .order_by(Article.published_at.desc())
                .limit(60)
            )
            for art, src in session.execute(stmt).all():
                pool.append(
                    {
                        "article_id": art.id,
                        "title": art.title,
                        "source_name": src.name if src else "Unknown",
                        "country_code": src.country_id if src else "",
                        "china_stance": "Unclassified",
                        "published_at": art.published_at.isoformat() if art.published_at else None,
                        "url": art.url,
                        "excerpt": str(getattr(art, "cleaned_text", None) or getattr(art, "content", None) or "")[:240],
                    }
                )
    return pool


def build_report_package(
    session: Session | None,
    *,
    report_type: str,
    payload: dict[str, Any],
) -> ReportPackageContract:
    """Single canonical composer for Daily (6ch+appendix), Weekly (8ch+appendix), Monthly (8ch+appendix)."""
    rt = report_type.lower().strip()
    chapter_defs = _CHAPTER_DEFS_BY_TYPE.get(rt, DAILY_CHAPTER_DEFS)
    sections_raw = payload.get("sections") or {}
    v1 = sections_raw.get("v1_stats") or {}
    g = v1.get("global") or {}
    summary_kpis = (sections_raw.get("summary") or {}).get("kpis") or {}
    assessments = payload.get("assessments") or {}
    assessments_meta = payload.get("assessments_meta") or {}
    visualizations = payload.get("visualizations") or extract_report_visualizations(payload)
    article_pool = _collect_pool_articles(session, payload)
    curated_global = curate_finding_evidence(article_pool, max_refs=3, include_counter=True)

    def _viz(*keys: str) -> list[dict[str, Any]]:
        # Chapters may reference visualizations that a given cadence does not produce (e.g. daily has no event_timeline)
        return [visualizations[k] for k in keys if visualizations.get(k) is not None]

    chapter_viz_map: dict[str, list[dict[str, Any]]] = {
        "chapter_3_reporting_overview": _viz("trend_line", "country_bar", "topic_delta", "stance_stacked"),
        "chapter_4_major_developments": _viz("event_timeline"),
        "chapter_1_executive_summary": _viz("trend_line"),
        "chapter_2_weekly_changes": _viz("trend_line"),
        "chapter_3_major_event_evolution": _viz("event_timeline"),
        "chapter_4_country_media_framing": _viz("country_bar"),
        "chapter_5_topic_narrative_dynamics": _viz("topic_delta"),
        "chapter_6_sentiment_stance": _viz("stance_stacked"),
        "chapter_2_monthly_overview": _viz("trend_line"),
        "chapter_3_structural_topic_dynamics": _viz("topic_delta"),
        "chapter_4_country_media_landscape": _viz("country_bar"),
        "chapter_5_major_events_review": _viz("event_timeline"),
        "chapter_7_sentiment_stance_dynamics": _viz("stance_stacked"),
    }

    built_sections: list[ReportSectionContract] = []
    seen_finding_keys: set[str] = set()
    for ch_id, ch_title, task_keys in chapter_defs:
        matched_tasks = [assessments[tk] for tk in task_keys if isinstance(assessments.get(tk), dict)]
        primary = matched_tasks[0] if matched_tasks else None

        raw_findings: list[dict[str, Any]] = []
        for mt in matched_tasks:
            for f in mt.get("key_findings") or []:
                if not isinstance(f, dict):
                    continue
                dedup_key = str(f.get("finding_id") or f.get("title") or f.get("conclusion") or "").strip().lower()
                if dedup_key and dedup_key in seen_finding_keys:
                    continue
                if dedup_key:
                    seen_finding_keys.add(dedup_key)
                raw_findings.append(f)

        norm_findings = [
            _normalize_finding(
                f,
                curated=curated_global,
                supporting_metrics={"global_article_count": int(g.get("article_count") or 0)},
            )
            for f in raw_findings[:5]
        ]

        if not norm_findings and ch_id.startswith("chapter_1_"):
            art_cnt = int(g.get("article_count") or summary_kpis.get("china_articles") or 0)
            delta = summary_kpis.get("delta")
            if delta is None:
                delta = summary_kpis.get("delta_vs_yesterday")
            cov = g.get("stance_coverage_rate")
            cadence_zh = "当日" if rt == "daily" else ("本周" if rt == "weekly" else "本月")
            norm_findings = [
                _normalize_finding(
                    {
                        "title": f"{cadence_zh}涉华报道总量 {art_cnt} 篇",
                        "finding_summary": (
                            f"统计窗口内共监测去重涉华报道 {art_cnt} 篇"
                            + (f"（环比变化 {delta:+d} 篇）" if isinstance(delta, int) else "")
                            + (f"，立场覆盖率 {cov * 100:.1f}%。" if isinstance(cov, (int, float)) else "。")
                        ),
                        "classification": "Fact",
                        "observed_change": f"delta={delta}" if delta is not None else "",
                        "interpretation": "该结论由 V1.0 确定性指标层生成；运行 Canonical 研判引擎后将补充深度归因。",
                        "confidence": "high" if art_cnt >= 5 else "low",
                    },
                    curated=curated_global,
                    supporting_metrics={"article_count": art_cnt, "delta": delta, "stance_coverage_rate": cov},
                )
            ]

        limitations: list[str] = []
        if ch_id == "appendix":
            ws = payload.get("window_spec") or {}
            if ws.get("is_partial_period"):
                limitations.append(str(ws.get("comparison_note") or "当前为未完整周期，已采用公平对比口径。"))
            if rt == "monthly":
                hist = sections_raw.get("historical_v1_stats") or []
                months_with_data = sum(1 for row in hist if isinstance(row, dict) and int(row.get("article_count") or 0) > 0)
                if months_with_data < 6:
                    limitations.append(f"当前有效历史月度基线仅 {months_with_data} 个月（不足 6 个月），长期结构性趋势需谨慎外推。")
            limitations.append("跨议题与跨板块文章允许重叠，不得将各议题文章数直接相加替代全球去重总量。")
            limitations.append("立场比例分母仅含已分类文章（Positive/Neutral/Negative），Unclassified 独立统计并展示覆盖率。")

        sec_summary = str((primary or {}).get("executive_summary") or "")
        if rt == "weekly" and ch_id == "chapter_3_major_event_evolution":
            evo_lines = [
                f"{ev.get('title') or ev.get('event_id')}：阶段 {ev.get('analysis_stage', 'Unknown')}，"
                f"本周 {ev.get('this_week_articles', 0)} 篇 / 上周 {ev.get('prev_week_articles', 0)} 篇，"
                f"新增国家 {ev.get('new_country_count', 0)} 个"
                for ev in (sections_raw.get("event_evolution") or [])
                if isinstance(ev, dict)
            ]
            if not sec_summary:
                sec_summary = "；".join(evo_lines[:6]) or "本周无可演化的重点事件（确定性报道增量为空）。"
        if rt == "monthly" and ch_id == "chapter_2_monthly_overview":
            conc = sections_raw.get("source_concentration") or {}
            new_c = sections_raw.get("new_countries") or []
            growth = summary_kpis.get("mom_growth_pct")
            top_shift = (sections_raw.get("topic_share_change") or [])[:3]
            shift_txt = "；".join(
                f"{t.get('topic')} {t.get('delta_pp', 0):+}pp" for t in top_shift if isinstance(t, dict)
            )
            if conc.get("total_articles"):
                sec_summary = (
                    f"全月涉华 {conc.get('total_articles')} 篇，月环比 "
                    + (f"{growth:+}%" if isinstance(growth, (int, float)) else "不适用（上月无样本）")
                    + f"；Top1 来源占比 {conc.get('top1_share_pct', 0)}%，Top3 占比 {conc.get('top3_share_pct', 0)}%；"
                    + "本月新进入国家："
                    + (", ".join(str(c) for c in new_c) if new_c else "无")
                    + (f"；主题占比变化最大：{shift_txt}" if shift_txt else "")
                    + "。"
                )
        if rt == "weekly" and ch_id == "appendix":
            conc = sections_raw.get("source_concentration") or {}
            new_c = sections_raw.get("new_countries") or []
            if conc.get("total_articles"):
                sec_summary = (
                    f"来源集中度：Top1 占比 {conc.get('top1_share_pct', 0)}%，Top3 占比 {conc.get('top3_share_pct', 0)}%，"
                    f"活跃来源 {conc.get('unique_sources', 0)} 个；本周新进入国家："
                    + (", ".join(str(c) for c in new_c) if new_c else "无")
                    + "。"
                )
        if not sec_summary and ch_id.startswith("chapter_1_"):
            sec_summary = str((sections_raw.get("summary") or {}).get("judgment_text") or (sections_raw.get("summary") or {}).get("overview_text") or "")

        built_sections.append(
            ReportSectionContract(
                section_id=ch_id,
                title=ch_title,
                summary=sec_summary,
                findings=norm_findings,
                evidence_refs=curated_global["evidence_refs"] if (ch_id.startswith("chapter_1_") or ch_id == "appendix") else [],
                metrics=[{"global": g, "kpis": summary_kpis, "window_spec": payload.get("window_spec") or {}}]
                if (ch_id.startswith("chapter_1_") or ch_id == "appendix")
                else [],
                visualizations=chapter_viz_map.get(ch_id, []),
                limitations=limitations,
                assessment_task_types=list(task_keys),
                status="completed" if primary else "rule_only",
            )
        )

    period_label = str(payload.get("period") or "")
    qg = payload.get("quality_gate") or {}
    qg_status = qg.get("status")
    val_status = "failed" if qg_status == "blocked" else ("needs_review" if qg_status == "passed_with_warnings" else "passed")
    completed_tasks = int((assessments_meta.get("meta") or {}).get("completed_tasks") or 0)
    gen_status = "completed" if completed_tasks > 0 else ("insufficient_data" if int(g.get("article_count") or 0) == 0 else "rule_only")
    exec_judgments = _build_executive_judgments(assessments, max_items=5)
    key_watchlist = _build_key_watchlist(assessments, max_items=5)

    return ReportPackageContract(
        report_id=f"{rt}:{period_label}",
        report_type=rt,  # type: ignore[arg-type]
        period={
            "label": period_label,
            "start": payload.get("period_start"),
            "end": payload.get("period_end"),
            "window_mode": (payload.get("window_spec") or {}).get("window_mode"),
            "is_partial_period": bool((payload.get("window_spec") or {}).get("is_partial_period")),
        },
        period_start=payload.get("period_start"),
        period_end=payload.get("period_end"),
        generated_at=datetime.now(timezone.utc).isoformat(),
        assessment_results=list(assessments.values()) if isinstance(assessments, dict) else [],
        executive_judgments=exec_judgments,
        key_watchlist=key_watchlist,
        sections=built_sections,
        evidence_refs=curated_global["evidence_refs"],
        methodology={
            "methodology_version": METHODOLOGY_VERSION,
            "taxonomy_version": TAXONOMY_V1_VERSION,
            "analysis_version": V1_ANALYSIS_VERSION,
            "package_version": REPORT_PACKAGE_VERSION,
        },
        coverage={
            "global_article_count": int(g.get("article_count") or 0),
            "stance_coverage_rate": g.get("stance_coverage_rate"),
            "countries_reporting": len(v1.get("countries") or v1.get("by_country") or []),
            "quality_gate": qg,
            "window_spec": payload.get("window_spec") or {},
        },
        limitations=next((sec.limitations for sec in built_sections if sec.section_id == "appendix"), []),
        generation_status=gen_status,  # type: ignore[arg-type]
        validation_status=val_status,  # type: ignore[arg-type]
        validation_notes=[str(w.get("detail") or w.get("message") or "") for w in (qg.get("warnings") or []) if isinstance(w, dict)],
        generation_metadata={
            "report_schema_version": REPORT_PACKAGE_VERSION,
            "quality_gate_status": qg_status,
            "orchestrator_version": assessments_meta.get("orchestrator_version"),
        },
    )


def save_report_snapshot(
    session: Session,
    report_type: str,
    payload: dict[str, Any],
) -> ReportSnapshot:
    period = str(payload.get("period") or "")
    schema_version = str(payload.get("schema_version") or REPORT_PACKAGE_VERSION)
    existing = session.scalar(
        select(ReportSnapshot)
        .where(ReportSnapshot.report_type == report_type, ReportSnapshot.period == period)
        .order_by(ReportSnapshot.created_at.desc())
        .limit(1)
    )
    if existing:
        existing.payload = payload
        existing.schema_version = schema_version
        session.flush()
        return existing
    snap = ReportSnapshot(
        id=str(uuid4()),
        report_type=report_type,
        period=period,
        schema_version=schema_version,
        payload=payload,
    )
    session.add(snap)
    session.flush()
    return snap


def get_report_snapshot(
    session: Session,
    report_type: str,
    period: str,
) -> dict[str, Any] | None:
    row = session.scalar(
        select(ReportSnapshot)
        .where(ReportSnapshot.report_type == report_type, ReportSnapshot.period == period)
        .order_by(ReportSnapshot.created_at.desc())
        .limit(1)
    )
    return dict(row.payload) if row and isinstance(row.payload, dict) else None


def render_report_package_markdown(package: ReportPackageContract | dict[str, Any]) -> str:
    """Single Markdown renderer for Daily, Weekly, and Monthly ReportPackageContract."""
    data = package.model_dump(mode="json") if isinstance(package, ReportPackageContract) else dict(package)
    period_obj = data.get("period")
    period_label = period_obj.get("label") if isinstance(period_obj, dict) else str(period_obj or "")
    meth = data.get("methodology") or {}
    lines: list[str] = [
        f"# GNI {str(data.get('report_type') or '').upper()} Intelligence Report — {period_label}",
        "",
        f"- **周期窗口**: `{data.get('period_start')}` → `{data.get('period_end')}`",
        f"- **方法论版本**: `{meth.get('methodology_version', METHODOLOGY_VERSION)}` / `{meth.get('taxonomy_version', TAXONOMY_V1_VERSION)}`",
        f"- **质量门禁**: `{data.get('validation_status', 'unknown')}`",
        "",
    ]
    exec_judgments = data.get("executive_judgments") or []
    if exec_judgments:
        lines.append("## Executive Judgments")
        lines.append("")
        for idx, j in enumerate(exec_judgments, start=1):
            rr = j.get("research_relevance") if isinstance(j.get("research_relevance"), dict) else {}
            doms = " / ".join(rr.get("domains") or [])
            lines.append(
                f"{idx}. **{j.get('title') or '核心判断'}**"
                + (f"（{j.get('information_type') or j.get('classification')}）" if (j.get("information_type") or j.get("classification")) else "")
                + (f" [{doms}]" if doms else "")
                + f"：{j.get('conclusion') or j.get('key_fact') or ''}"
            )
        lines.append("")

    key_watch = data.get("key_watchlist") or []
    if key_watch:
        lines.append("## Key Watchlist")
        lines.append("")
        for w in key_watch:
            tc = w.get("time_certainty") or "undated"
            et = f"（{w.get('expected_time')}）" if w.get("expected_time") else ""
            lines.append(f"- [{tc}]{et} **{w.get('observation_object') or '观察项'}**：{w.get('signal') or w.get('potential_trigger') or ''}")
        lines.append("")

    for sec in data.get("sections") or []:
        lines.append(f"## {sec.get('title')}")
        lines.append("")
        if sec.get("summary"):
            lines.append(str(sec["summary"]))
            lines.append("")
        sec_findings = sec.get("findings") or sec.get("key_findings") or []
        for idx, f in enumerate(sec_findings, start=1):
            lines.append(f"### {idx}. {f.get('title') or '关键发现'}")
            if f.get("finding_summary"):
                lines.append(f"- **发现**：{f['finding_summary']}")
            interp = f.get("interpretation")
            interp_txt = interp.get("description") if isinstance(interp, dict) else interp
            if interp_txt:
                lines.append(f"- **解释**：{interp_txt}")
            rr = f.get("research_relevance")
            if isinstance(rr, dict) and (rr.get("domains") or rr.get("relevance_explanation")):
                doms = "、".join(rr.get("domains") or [])
                lines.append(
                    f"- **研究关联**：{doms}"
                    + (f" — {rr.get('relevance_explanation')}" if rr.get("relevance_explanation") else "")
                )
                if rr.get("transmission_channels"):
                    lines.append(f"- **潜在传导机制**：{'；'.join(rr['transmission_channels'])}")
            if f.get("confidence_basis"):
                lines.append(f"- **置信度依据**：{'；'.join(f['confidence_basis'])}")
            refs = f.get("evidence_refs") or []
            if refs:
                ref_str = "；".join(
                    f"[{r.get('source_name') or r.get('type') or '源'}/{r.get('country_code') or r.get('ref_id') or '-'}] {r.get('title') or r.get('label') or ''}"
                    for r in refs[:3]
                )
                lines.append(f"- **代表证据**：{ref_str}")
            counter = f.get("counter_evidence") or []
            if counter:
                c_str = "；".join(
                    f"[{r.get('source_name') or r.get('type') or '源'}/{r.get('china_stance') or r.get('ref_id') or '-'}] {r.get('title') or r.get('label') or ''}"
                    for r in counter[:2]
                )
                lines.append(f"- **反证/对照视角**：{c_str}")
            lines.append("")
        for lim in sec.get("limitations") or []:
            lines.append(f"- *口径与局限*：{lim}")
        if sec.get("limitations"):
            lines.append("")
    return "\n".join(lines).strip() + "\n"
