"""Deterministic Top Events heat sparklines (daily article counts per event)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
import json
import re
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from gni.infrastructure.models import Article, Event, EventArticle
from gni.metrics.definitions import CHINA_INCLUDE_LEVELS

SHANGHAI = ZoneInfo("Asia/Shanghai")


def _as_utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def build_event_heat(
    session: Session,
    *,
    end_date: date,
    days: int = 14,
    limit: int = 8,
) -> dict[str, Any]:
    """Compute top-event daily article counts over [end_date - days + 1, end_date] (Asia/Shanghai).

    Uses strict published_at windowing and China-included non-excluded articles.
    """
    n_days = max(1, int(days))
    start_date = end_date - timedelta(days=n_days - 1)
    dates = [(start_date + timedelta(days=i)).isoformat() for i in range(n_days)]
    date_to_idx = {d: i for i, d in enumerate(dates)}

    win_start_utc = datetime(start_date.year, start_date.month, start_date.day, tzinfo=SHANGHAI).astimezone(
        timezone.utc
    )
    win_end_utc = (
        datetime(end_date.year, end_date.month, end_date.day, tzinfo=SHANGHAI) + timedelta(days=1)
    ).astimezone(timezone.utc)

    rows = session.execute(
        select(
            Event.id,
            Event.title,
            Event.importance_score,
            Article.id,
            Article.published_at,
        )
        .join(EventArticle, EventArticle.event_id == Event.id)
        .join(Article, Article.id == EventArticle.article_id)
        .where(
            Article.exclude_from_metrics.is_(False),
            Article.china_relevance_level.in_(list(CHINA_INCLUDE_LEVELS)),
            Article.published_at.isnot(None),
            Article.published_at >= win_start_utc,
            Article.published_at < win_end_utc,
        )
    ).all()

    meta: dict[str, tuple[str, float]] = {}
    seen_pairs: set[tuple[str, str]] = set()
    counts: dict[str, list[int]] = defaultdict(lambda: [0] * n_days)

    for eid, title, imp, aid, pub in rows:
        if not pub:
            continue
        pair = (str(eid), str(aid))
        if pair in seen_pairs:
            continue
        seen_pairs.add(pair)
        day_str = _as_utc(pub).astimezone(SHANGHAI).date().isoformat()
        idx = date_to_idx.get(day_str)
        if idx is None:
            continue
        counts[str(eid)][idx] += 1
        if str(eid) not in meta:
            meta[str(eid)] = (str(title or "Untitled event"), float(imp or 0.0))

    items: list[dict[str, Any]] = []
    for eid, daily_counts in counts.items():
        total = sum(daily_counts)
        if total <= 0:
            continue
        title, imp = meta[eid]
        # Surging heuristic: recent 2 days carry >=50% of window volume and exceed prior daily average
        recent_n = min(2, n_days)
        recent_sum = sum(daily_counts[-recent_n:])
        prior_days = max(n_days - recent_n, 1)
        prior_avg = (total - recent_sum) / prior_days
        surging = total >= 2 and recent_sum >= max(2, total * 0.5) and (recent_sum / recent_n) > prior_avg * 1.5
        items.append(
            {
                "event_id": eid,
                "title": title,
                "total_articles": total,
                "importance_score": round(imp, 3),
                "surging": surging,
                "daily_counts": daily_counts,
            }
        )

    items.sort(key=lambda x: (-int(x["total_articles"]), -float(x["importance_score"]), x["title"]))
    return {
        "window_start": dates[0],
        "window_end": dates[-1],
        "dates": dates,
        "items": items[:limit],
    }


_CJK_RE = re.compile(r"[\u4e00-\u9fff]")


def load_cached_event_titles_zh(
    session: Session,
    report_type: str,
    period: str,
) -> dict[str, str]:
    """Read previously translated event_heat Chinese titles from the persisted report snapshot."""
    from gni.infrastructure.models import ReportSnapshot

    snap = session.execute(
        select(ReportSnapshot).where(
            ReportSnapshot.report_type == report_type,
            ReportSnapshot.period == period,
        )
    ).scalar_one_or_none()
    if not snap or not isinstance(snap.payload, dict):
        return {}
    eh = (snap.payload.get("sections") or {}).get("event_heat")
    if not isinstance(eh, dict):
        return {}
    out: dict[str, str] = {}
    for it in eh.get("items") or []:
        if not isinstance(it, dict):
            continue
        eid = str(it.get("event_id") or "").strip()
        zh = str(it.get("title_zh") or "").strip()
        if eid and zh and _CJK_RE.search(zh):
            out[eid] = zh
    return out


def translate_event_heat_titles(
    event_heat: dict[str, Any] | None,
    *,
    assessments: dict[str, Any] | None = None,
    cached_titles: dict[str, str] | None = None,
    llm_client: Any = None,
    allow_llm: bool = True,
) -> dict[str, Any] | None:
    """Populate `title_zh` on event_heat items using existing AI interpretations, cache, or a lightweight LLM call."""
    if not event_heat or not isinstance(event_heat.get("items"), list):
        return event_heat

    ai_titles: dict[str, str] = dict(cached_titles or {})
    ev_analysis = (assessments or {}).get("event_analysis")
    if isinstance(ev_analysis, dict):
        for interp in ev_analysis.get("event_interpretations") or []:
            if not isinstance(interp, dict):
                continue
            eid = str(interp.get("event_id") or "").strip()
            t = str(interp.get("title") or "").strip()
            if eid and t and _CJK_RE.search(t):
                ai_titles[eid] = t

    to_translate: dict[str, str] = {}
    for item in event_heat["items"]:
        if not isinstance(item, dict):
            continue
        eid = str(item.get("event_id") or "")
        raw_title = str(item.get("title") or "").strip()
        if eid in ai_titles:
            item["title_zh"] = ai_titles[eid]
        elif item.get("title_zh") and _CJK_RE.search(str(item["title_zh"])):
            continue
        elif _CJK_RE.search(raw_title):
            item["title_zh"] = raw_title
        elif eid and raw_title:
            to_translate[eid] = raw_title

    if not to_translate or not allow_llm:
        return event_heat

    try:
        from gni.analysis.deepseek import DeepSeekLLMProvider, _extract_json
        from gni.core.config import get_settings

        client = llm_client
        if client is None:
            cfg = get_settings()
            if not getattr(cfg, "llm_api_key", None):
                return event_heat
            client = DeepSeekLLMProvider(cfg)

        res = client.generate_json(
            system_prompt=(
                "你是中文新闻情报编辑。请将输入的英文事件标题逐条翻译为简洁、客观的简体中文新闻事件标题（每条不超过28字）。"
                '仅输出合法 JSON：{"translations": {"<event_id>": "<中文标题>"}}。'
            ),
            user_prompt=json.dumps(to_translate, ensure_ascii=False),
            temperature=0.1,
            max_tokens=1000,
            timeout=30.0,
            max_retries=1,
        )
        parsed = res.parsed if res and isinstance(getattr(res, "parsed", None), dict) else None
        if not parsed and res and getattr(res, "raw_text", None):
            parsed = _extract_json(res.raw_text)
        trans = (parsed or {}).get("translations") if isinstance(parsed, dict) else None
        if isinstance(trans, dict):
            for item in event_heat["items"]:
                if not isinstance(item, dict):
                    continue
                eid = str(item.get("event_id") or "")
                zh = trans.get(eid)
                if isinstance(zh, str) and zh.strip():
                    item["title_zh"] = zh.strip()
    except Exception:
        pass

    return event_heat

