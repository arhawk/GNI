"""Weekly Intelligence Report — rule assembly schema v1 + V1.0 stats + LLM Intelligence Layer."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from gni.alerts.service import build_alerts_payload
from gni.analysis.stance_util import extract_v1_china_stance, extract_v1_topics, primary_stance_label
from gni.core.config import get_settings
from gni.events.service import list_events
from gni.infrastructure.models import Article, Event, EventArticle, ReportSnapshot, Source
from gni.metrics.definitions import (
    CHINA_INCLUDE_LEVELS,
    METHODOLOGY_VERSION,
    METRIC_DEFINITION_VERSION,
    TAXONOMY_V1_VERSION,
)
from gni.metrics.service import _latest_analyses, run_v1_stat_snapshots
from gni.reports.event_heat import (
    build_event_heat,
    load_cached_event_titles_zh,
    translate_event_heat_titles,
)
from gni.reports.validate import EVENT_ANALYSIS_STAGES, validate_weekly_report
from gni.reports.window import resolve_display_event_time

SCHEMA_VERSION = "weekly_report_schema_v1"
DISCLAIMER = (
    "全球对华监测周报 · 遵循 GNI 统计口径 V1.0（methodology_v1.0）："
    "以唯一文章数（Article Count）为基础单位，按 published_at 与信源所属国家统计；"
    "对华立场三分类不含 Unclassified 分母并同步披露立场判定覆盖率。"
)


def _tz() -> ZoneInfo:
    try:
        return ZoneInfo(get_settings().report_timezone or "Asia/Shanghai")
    except Exception:  # noqa: BLE001
        return ZoneInfo("Asia/Shanghai")


def _aware(t: datetime | None) -> datetime | None:
    if t is None:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _week_window(end_day: date | None = None) -> tuple[date, datetime, datetime, date, datetime, datetime]:
    """Return (week_end_date, win_start, win_end, prev_end_date, prev_start, prev_end)."""
    tz = _tz()
    today = end_day or datetime.now(tz).date()
    # Week ending on `today` (inclusive), 7 calendar days
    week_start_date = today - timedelta(days=6)
    win_start = datetime(week_start_date.year, week_start_date.month, week_start_date.day, tzinfo=tz)
    win_end = datetime(today.year, today.month, today.day, tzinfo=tz) + timedelta(days=1)
    prev_end_date = week_start_date - timedelta(days=1)
    prev_start_date = prev_end_date - timedelta(days=6)
    prev_start = datetime(
        prev_start_date.year, prev_start_date.month, prev_start_date.day, tzinfo=tz
    )
    prev_end = win_start
    return today, win_start, win_end, prev_end_date, prev_start, prev_end


def _in_window(ts: datetime | None, start: datetime, end: datetime) -> bool:
    t = _aware(ts)
    if t is None:
        return False
    return start <= t.astimezone(start.tzinfo) < end


def _source_bucket(src: Source | None) -> str:
    if not src:
        return "unknown"
    scope = (src.feed_scope or "").upper()
    if scope == "GOVERNMENT_RELEASES":
        return "government_comms"
    ownership = (src.ownership_type or "").lower()
    ctrl = (src.government_control_level or "").lower()
    if ownership in {"public", "public_law"} or ctrl == "low":
        return "public_service"
    if ctrl in {"high", "medium"} or ownership in {"government", "state"}:
        return "state_controlled"
    return "other"


def _fmt_pct(rate: float | None) -> float | None:
    return round(float(rate) * 100.0, 1) if isinstance(rate, (int, float)) else None


_PEAK_MIN_ARTICLES = 5
_PEAK_MULTIPLIER = 2.0


def _topic_share_change(topic_this: Counter[str], topic_last: Counter[str]) -> list[dict[str, Any]]:
    """Per-topic share (primary-topic basis) this period vs previous, with pp delta, sorted by |delta|."""
    total_this = sum(topic_this.values())
    total_last = sum(topic_last.values())
    rows: list[dict[str, Any]] = []
    for t in set(topic_this) | set(topic_last):
        s_this = topic_this.get(t, 0) / total_this * 100.0 if total_this else 0.0
        s_last = topic_last.get(t, 0) / total_last * 100.0 if total_last else 0.0
        rows.append(
            {
                "topic": t,
                "share_this_pct": round(s_this, 1),
                "share_last_pct": round(s_last, 1),
                "delta_pp": round(s_this - s_last, 1),
            }
        )
    rows.sort(key=lambda x: -abs(float(x["delta_pp"])))
    return rows


def _source_concentration_block(
    articles: list[Article],
    sources: dict[str, Source],
    top_n: int = 5,
) -> dict[str, Any]:
    """Top-source share of article volume (article-level, published_at window already applied by caller)."""
    source_counter: Counter[str] = Counter(a.source_id for a in articles)
    total = len(articles)
    top_sources: list[dict[str, Any]] = []
    for sid, n in source_counter.most_common(top_n):
        src = sources.get(sid)
        top_sources.append(
            {
                "source_id": sid,
                "source_name": src.name if src else sid,
                "country_id": src.country_id if src else None,
                "article_count": n,
                "share_pct": round(n / total * 100.0, 1) if total else 0.0,
            }
        )
    return {
        "total_articles": total,
        "unique_sources": len(source_counter),
        "top1_share_pct": top_sources[0]["share_pct"] if top_sources else 0.0,
        "top3_share_pct": round(sum(s["share_pct"] for s in top_sources[:3]), 1),
        "top_sources": top_sources,
    }


def _classify_event_stage(
    *,
    this_week: int,
    prev_week: int,
    first_seen_this_week: bool,
    new_countries: int,
) -> str:
    """Deterministic 7-stage classification of an event's weekly coverage trajectory.

    Rules are applied in order; anything not matched falls back to ``Unknown``.
    Counts are article-level (published_at window), never LLM-derived.
    """
    if this_week == 0 and prev_week == 0:
        return "Dormant"
    if this_week == 0:
        return "Declining"
    if first_seen_this_week:
        return "Emerging"
    if new_countries > 0 and this_week >= prev_week:
        return "Spreading"
    if this_week >= _PEAK_MIN_ARTICLES and this_week >= _PEAK_MULTIPLIER * max(prev_week, 1):
        return "Peak"
    if this_week < prev_week:
        return "Declining"
    if this_week >= 2 and prev_week >= 2:
        return "Sustained"
    return "Unknown"


def build_weekly_report(
    session: Session,
    *,
    end_day: date | str | None = None,
    persist_snapshot: bool = True,
    analyze: bool = False,
    analyze_tasks: list[str] | None = None,
    force_analyze: bool = False,
    llm_client: Any = None,
    orchestrator_profile: str = "core",
) -> dict[str, Any]:
    if isinstance(end_day, str):
        end_day = date.fromisoformat(end_day)
    week_end, win_start, win_end, prev_label, prev_start, prev_end = _week_window(end_day)

    sources = {s.id: s for s in session.scalars(select(Source)).all()}
    articles = list(session.scalars(select(Article)).all())
    articles_by_id = {a.id: a for a in articles}
    analyses = _latest_analyses(session, [a.id for a in articles])

    def china_in(start: datetime, end: datetime) -> list[Article]:
        out = []
        for a in articles:
            if a.exclude_from_metrics:
                continue
            if a.china_relevance_level not in CHINA_INCLUDE_LEVELS:
                continue
            if _in_window(a.published_at, start, end):
                out.append(a)
        return out

    this_week = china_in(win_start, win_end)
    last_week = china_in(prev_start, prev_end)

    topic_this: Counter[str] = Counter()
    topic_last: Counter[str] = Counter()
    frame_this: Counter[str] = Counter()
    sent_by_country: dict[str, Counter[str]] = defaultdict(Counter)
    stance_by_country: dict[str, Counter[str]] = defaultdict(Counter)
    by_country: Counter[str] = Counter()
    by_bucket: Counter[str] = Counter()

    for a in this_week:
        src = sources.get(a.source_id)
        cid = src.country_id if src else "??"
        by_country[cid] += 1
        by_bucket[_source_bucket(src)] += 1
        structured = (analyses[a.id].structured_result if a.id in analyses else None) or {}
        topics = structured.get("topics") or {}
        framing = structured.get("framing") or {}
        sentiment = structured.get("sentiment") or {}
        primary_t = topics.get("primary") if isinstance(topics, dict) else None
        primary_f = framing.get("primary") if isinstance(framing, dict) else None
        if isinstance(primary_t, str):
            topic_this[primary_t] += 1
        if isinstance(primary_f, str):
            frame_this[primary_f] += 1
        if src and src.feed_scope != "GOVERNMENT_RELEASES":
            lab = sentiment.get("label") if isinstance(sentiment, dict) else None
            if lab in {"positive", "negative", "neutral", "mixed"}:
                sent_by_country[cid][lab] += 1
            sl = primary_stance_label(structured)
            if sl != "unknown":
                stance_by_country[cid][sl] += 1

    for a in last_week:
        structured = (analyses[a.id].structured_result if a.id in analyses else None) or {}
        topics = structured.get("topics") or {}
        primary_t = topics.get("primary") if isinstance(topics, dict) else None
        if isinstance(primary_t, str):
            topic_last[primary_t] += 1

    topic_trends = []
    all_topics = set(topic_this) | set(topic_last)
    for t in sorted(all_topics, key=lambda x: -topic_this.get(x, 0)):
        cur, prev = topic_this.get(t, 0), topic_last.get(t, 0)
        if prev == 0 and cur > 0:
            status = "new"
        elif cur == 0 and prev > 0:
            status = "fading"
        elif cur > prev:
            status = "rising"
        elif cur < prev:
            status = "falling"
        else:
            status = "stable"
        topic_trends.append(
            {"topic": t, "this_week": cur, "last_week": prev, "delta": cur - prev, "status": status}
        )

    # --- Deterministic weekly extensions (article-level; V1.0 functions untouched) ---
    topic_share_change = _topic_share_change(topic_this, topic_last)
    source_concentration = _source_concentration_block(this_week, sources)

    last_countries: set[str] = set()
    for a in last_week:
        src = sources.get(a.source_id)
        last_countries.add(src.country_id if src else "??")
    new_countries = sorted(set(by_country) - last_countries)

    matrix: dict[str, Counter[str]] = defaultdict(Counter)
    for a in this_week:
        src = sources.get(a.source_id)
        cid = src.country_id if src else "??"
        structured = (analyses[a.id].structured_result if a.id in analyses else None) or {}
        sver = analyses[a.id].schema_version if a.id in analyses else None
        for tid in extract_v1_topics(structured, schema_version=sver):
            matrix[cid][tid] += 1
    country_issue_matrix = {
        "note": "多标签重叠口径：同一篇文章可计入多个议题，行和不等于该国文章数。",
        "by_country": {c: dict(cnt.most_common(8)) for c, cnt in matrix.items()},
    }

    events = list_events(
        session,
        limit=80,
        window_start=win_start - timedelta(days=14),
        window_end=win_end + timedelta(days=1),
    )
    ev_ids_all = [e["id"] for e in events if e.get("id")]
    db_events = {
        ev.id: ev for ev in session.scalars(select(Event).where(Event.id.in_(ev_ids_all))).all()
    } if ev_ids_all else {}
    links_by_eid: dict[str, list[str]] = defaultdict(list)
    if ev_ids_all:
        for lk in session.scalars(select(EventArticle).where(EventArticle.event_id.in_(ev_ids_all))).all():
            links_by_eid[lk.event_id].append(lk.article_id)

    major = []
    for e in events:
        eid = e.get("id")
        if not eid:
            continue
        ev_obj = db_events.get(eid)
        linked_ids = links_by_eid.get(eid) or []
        ev_articles = [articles_by_id[aid] for aid in linked_ids if aid in articles_by_id]
        this_w_arts = [a for a in ev_articles if _in_window(a.published_at, win_start, win_end)]
        prev_w_arts = [a for a in ev_articles if _in_window(a.published_at, prev_start, prev_end)]

        fs = e.get("first_seen_at") or e.get("window_start") or e.get("updated_at")
        try:
            edt = datetime.fromisoformat(str(fs).replace("Z", "+00:00")) if fs else None
        except ValueError:
            edt = None
        if not this_w_arts and edt and not _in_window(edt, win_start - timedelta(days=14), win_end):
            continue

        countries_set: set[str] = set()
        sources_set: set[str] = set()
        first_by_country: dict[str, str] = {}
        evidence_rows: list[dict[str, Any]] = []
        for art in sorted(
            ev_articles,
            key=lambda a: (_aware(a.published_at) or datetime.min.replace(tzinfo=timezone.utc)),
        ):
            src = sources.get(art.source_id)
            cid = src.country_id if src else None
            if cid:
                countries_set.add(cid)
                if art.published_at and cid not in first_by_country:
                    first_by_country[cid] = art.published_at.isoformat()
            sources_set.add(art.source_id)
            ana = analyses.get(art.id)
            structured = (ana.structured_result if ana else None) or {}
            sver = ana.schema_version if ana else None
            evidence_rows.append(
                {
                    "article_id": art.id,
                    "title": art.title,
                    "country_id": cid,
                    "source_id": art.source_id,
                    "url": art.url,
                    "published_at": art.published_at.isoformat() if art.published_at else None,
                    "stance_label": extract_v1_china_stance(structured, schema_version=sver),
                    "framing": (structured.get("framing") or {}).get("primary")
                    if isinstance(structured.get("framing"), dict)
                    else None,
                }
            )

        prev_countries = {
            sources[a.source_id].country_id
            for a in prev_w_arts
            if a.source_id in sources and sources[a.source_id].country_id
        }
        new_country_count = len(countries_set - prev_countries) if this_w_arts else 0
        first_seen_this_week = edt is not None and _in_window(edt, win_start, win_end)
        analysis_stage = _classify_event_stage(
            this_week=len(this_w_arts),
            prev_week=len(prev_w_arts),
            first_seen_this_week=first_seen_this_week,
            new_countries=new_country_count,
        )

        display_event_time, event_time_basis = resolve_display_event_time(
            ev_obj.event_time if ev_obj and ev_obj.event_time else None,
            [a.published_at for a in ev_articles],
        )
        by_country_views: list[dict[str, Any]] = []
        c_groups: dict[str, list[dict[str, Any]]] = {}
        for er in evidence_rows:
            ecid = er.get("country_id")
            if ecid:
                c_groups.setdefault(ecid, []).append(er)
        for cid, rows_c in sorted(c_groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
            st_cnt = Counter(r.get("stance_label") for r in rows_c if r.get("stance_label") and r.get("stance_label") != "Unclassified")
            fr_cnt = Counter(r.get("framing") for r in rows_c if r.get("framing"))
            dom_st = st_cnt.most_common(1)[0][0] if st_cnt else "Unclassified"
            dom_fr = fr_cnt.most_common(1)[0][0] if fr_cnt else None
            sample_arts = [
                {
                    "article_id": r.get("article_id"),
                    "title": r.get("title"),
                    "source_name": (sources.get(r.get("source_id") or "").name if sources.get(r.get("source_id") or "") else r.get("source_id")),
                }
                for r in rows_c[::-1]
                if r.get("title")
            ][:2]
            by_country_views.append(
                {
                    "country_id": cid,
                    "article_count": len(rows_c),
                    "dominant_stance": dom_st,
                    "frame": dom_fr,
                    "sample_articles": sample_arts,
                    "href": f"/explorer/countries?c={cid}",
                }
            )

        major.append(
            {
                "id": eid,
                "event_id": eid,
                "title": e.get("title"),
                "status": e.get("status"),
                "analysis_stage": analysis_stage,
                "new_country_count": new_country_count,
                "importance_score": e.get("importance_score"),
                "article_count": len(ev_articles) or e.get("article_count") or 0,
                "this_week_articles": len(this_w_arts),
                "prev_week_articles": len(prev_w_arts),
                "actor_key": ev_obj.actor_key if ev_obj else e.get("actor_key"),
                "action_key": ev_obj.action_key if ev_obj else e.get("action_key"),
                "object_key": ev_obj.object_key if ev_obj else None,
                "event_time": display_event_time.isoformat() if display_event_time else e.get("event_time"),
                "event_time_basis": event_time_basis,
                "first_seen_at": e.get("first_seen_at"),
                "coverage": {
                    "article_count": len(ev_articles) or e.get("article_count") or 0,
                    "country_count": len(countries_set),
                    "source_count": len(sources_set),
                    "countries": sorted(countries_set),
                },
                "country_first_reported_at": first_by_country,
                "by_country_views": by_country_views,
                "evidence": evidence_rows[-10:][::-1],
                "href": f"/events/{eid}",
            }
        )
    major.sort(
        key=lambda x: (
            -(x.get("this_week_articles") or 0),
            -(x.get("importance_score") or 0),
            -(x.get("article_count") or 0),
        )
    )
    major = major[:12]

    evolution = [
        {
            "event_id": m["id"],
            "title": m["title"],
            "event_time": m.get("event_time"),
            "first_seen_at": m.get("first_seen_at"),
            "this_week_articles": m.get("this_week_articles", 0),
            "prev_week_articles": m.get("prev_week_articles", 0),
            "analysis_stage": m.get("analysis_stage", "Unknown"),
            "new_country_count": m.get("new_country_count", 0),
            "countries": (m.get("coverage") or {}).get("countries") or [],
            "country_first_reported_at": m.get("country_first_reported_at") or {},
            "event_change_note": "事件本体变化需结合时间线与 LLM 事件演化分析；此处列确定性报道增量与国别跟进时间。",
            "coverage_focus_note": (
                f"本周关联报道 {m.get('this_week_articles', 0)} 篇"
                f"（上周 {m.get('prev_week_articles', 0)} 篇，累计 {m.get('article_count') or 0} 篇，"
                f"覆盖 {(m.get('coverage') or {}).get('country_count', 0)} 国）。"
            ),
        }
        for m in major[:6]
    ]

    # Cross-country frames for top topics
    cross = []
    for topic, _ in topic_this.most_common(4):
        frames_by_c: dict[str, Counter[str]] = defaultdict(Counter)
        for a in this_week:
            structured = (analyses[a.id].structured_result if a.id in analyses else None) or {}
            topics = structured.get("topics") or {}
            if (topics.get("primary") if isinstance(topics, dict) else None) != topic:
                continue
            src = sources.get(a.source_id)
            cid = src.country_id if src else "??"
            framing = structured.get("framing") or {}
            pf = framing.get("primary") if isinstance(framing, dict) else None
            if isinstance(pf, str):
                frames_by_c[cid][pf] += 1
        cross.append(
            {
                "topic": topic,
                "by_country": {
                    c: [{"frame": f, "count": n} for f, n in cnt.most_common(3)]
                    for c, cnt in frames_by_c.items()
                },
            }
        )

    try:
        alerts = build_alerts_payload(session, window_start=win_start, window_end=win_end)
        signals = (alerts.get("intelligence") or [])[:10]
    except Exception:  # noqa: BLE001
        signals = []

    overview = (
        f"监测周（至 {week_end.isoformat()}）涉华报道 {len(this_week)} 篇"
        f"（上周同期 {len(last_week)}，Δ {len(this_week) - len(last_week)}）；"
        f"覆盖约 {len(by_country)} 国。主题与情感见分章；样本非全球舆论。"
    )

    v1_this = run_v1_stat_snapshots(
        session, period_start=win_start, period_end=win_end, persist=False
    )
    v1_prev = run_v1_stat_snapshots(
        session, period_start=prev_start, period_end=prev_end, persist=False
    )

    # 4-week rolling deterministic V1.0 history (honest about missing weeks)
    historical_v1_stats: list[dict[str, Any]] = []
    for offset in range(3, -1, -1):
        hs = win_start - timedelta(days=7 * offset)
        he = win_end - timedelta(days=7 * offset)
        if offset == 0:
            g = (v1_this["by_scope"] or {}).get("global") or {}
        elif offset == 1:
            g = (v1_prev["by_scope"] or {}).get("global") or {}
        else:
            hsnap = run_v1_stat_snapshots(
                session, period_start=hs, period_end=he, persist=False, include_zero_taxonomy=False
            )
            g = (hsnap["by_scope"] or {}).get("global") or {}
        historical_v1_stats.append(
            {
                "label": f"{hs.date().isoformat()}~{(he - timedelta(days=1)).date().isoformat()}",
                "article_count": int(g.get("article_count") or 0),
                "positive_pct": _fmt_pct(g.get("positive_rate")),
                "neutral_pct": _fmt_pct(g.get("neutral_rate")),
                "negative_pct": _fmt_pct(g.get("negative_rate")),
                "stance_coverage_pct": _fmt_pct(g.get("stance_coverage_rate")),
            }
        )

    payload: dict[str, Any] = {
        "report_type": "weekly",
        "schema_version": SCHEMA_VERSION,
        "methodology_version": METHODOLOGY_VERSION,
        "taxonomy_version": TAXONOMY_V1_VERSION,
        "period": f"{(week_end - timedelta(days=6)).isoformat()}_{week_end.isoformat()}",
        "period_start": win_start.isoformat(),
        "period_end": win_end.isoformat(),
        "prev_period_end": prev_label.isoformat(),
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "disclaimer": DISCLAIMER,
        "metric_definition_version": METRIC_DEFINITION_VERSION,
        "generator": "rule_weekly_v1",
        "article_count": len(this_week),
        "sections": {
            "v1_stats": v1_this["by_scope"],
            "v1_stats_prev": v1_prev["by_scope"],
            "historical_v1_stats": historical_v1_stats,
            "summary": {
                "overview_text": overview,
                "kpis": {
                    "china_articles": len(this_week),
                    "prev_week_articles": len(last_week),
                    "delta": len(this_week) - len(last_week),
                    "reporting_countries": len(by_country),
                    "major_events": len(major),
                },
                "top_changes": topic_trends[:5],
                "source_buckets": dict(by_bucket),
            },
            "major_events": major,
            "event_heat": build_event_heat(session, end_date=week_end, days=7, limit=8),
            "event_evolution": evolution,
            "cross_country_narrative": cross,
            "topic_trends": topic_trends[:15],
            "topic_share_change": topic_share_change[:15],
            "source_concentration": source_concentration,
            "new_countries": new_countries,
            "country_issue_matrix": country_issue_matrix,
            "event_stage_legend": list(EVENT_ANALYSIS_STAGES),
            "sentiment_stance": {
                "by_country_sentiment": {c: dict(cnt) for c, cnt in sent_by_country.items()},
                "by_country_stance": {c: dict(cnt) for c, cnt in stance_by_country.items()},
                "note": "政府传播源已排除出媒体情感主统计；立场按 Target 绑定。",
            },
            "signals": signals,
            "quality": {
                "window_days": 7,
                "weeks_with_history": sum(1 for w in historical_v1_stats if w["article_count"] > 0),
                "notes": [
                    "规则确定性统计 + 可选 LLM 情报解读层；无社媒公众兴趣曲线。",
                    DISCLAIMER,
                ],
            },
        },
        "narratives": {
            "executive": overview,
            "topics": "主题环比见 Topic Trends；量变≠态度变。",
            "signals": f"本周情报信号 {len(signals)} 条。",
        },
    }

    from gni.reports.orchestrator import ReportOrchestrator

    orch = ReportOrchestrator()
    if analyze:
        orch_res = orch.run(
            session,
            report_type="weekly",
            payload=payload,
            profile=orchestrator_profile,
            tasks=analyze_tasks,
            force=force_analyze,
            llm_client=llm_client,
        )
    else:
        orch_res = orch.load_cached(
            session,
            report_type="weekly",
            payload=payload,
        )
    payload["assessments"] = orch_res.serialized_assessments()
    payload["assessments_meta"] = orch_res.assessments_meta
    translate_event_heat_titles(
        payload["sections"].get("event_heat"),
        assessments=payload["assessments"],
        cached_titles=load_cached_event_titles_zh(session, "weekly", payload["period"]),
        llm_client=llm_client,
        allow_llm=analyze,
    )

    if (payload["assessments_meta"].get("meta") or {}).get("completed_tasks", 0) > 0:
        payload["generator"] = "rule_weekly_v1+canonical_orchestrator"

    from gni.reports.package_composer import build_report_package, extract_report_visualizations
    from gni.reports.quality_gate import evaluate_report_quality_gate
    from gni.reports.window import resolve_weekly_window

    payload["window_spec"] = resolve_weekly_window(week_end).to_dict()
    payload["visualizations"] = extract_report_visualizations(payload)
    payload["validation"] = validate_weekly_report(payload)
    payload["quality_gate"] = evaluate_report_quality_gate(payload)
    payload["report_package"] = build_report_package(
        session, report_type="weekly", payload=payload
    ).model_dump(mode="json")

    if persist_snapshot:
        _upsert_snapshot(session, "weekly", payload["period"], SCHEMA_VERSION, payload)
    return payload


def _upsert_snapshot(
    session: Session,
    report_type: str,
    period: str,
    schema_version: str,
    payload: dict[str, Any],
) -> None:
    existing = session.scalar(
        select(ReportSnapshot).where(
            ReportSnapshot.report_type == report_type,
            ReportSnapshot.period == period,
        ).limit(1)
    )
    if existing:
        existing.payload = payload
        existing.schema_version = schema_version
    else:
        session.add(
            ReportSnapshot(
                id=str(uuid4()),
                report_type=report_type,
                period=period,
                schema_version=schema_version,
                payload=payload,
            )
        )
    session.flush()


def render_weekly_markdown(payload: dict[str, Any]) -> str:
    """Delegate Weekly Markdown rendering to the single canonical package_composer."""
    from gni.reports.package_composer import build_report_package, render_report_package_markdown

    pkg = payload.get("report_package") or build_report_package(None, report_type="weekly", payload=payload).model_dump(mode="json")
    return render_report_package_markdown(pkg)
