"""Deterministic Top Events heat sparklines (daily article counts per event)."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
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
