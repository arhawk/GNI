"""Daily report: monitored countries with zero articles stay visible in the stance table."""

from __future__ import annotations

from datetime import datetime, timezone

from gni.reports.daily import _country_scope_stance_rows

START = datetime(2026, 11, 25, 16, 0, tzinfo=timezone.utc)
END = datetime(2026, 11, 26, 16, 0, tzinfo=timezone.utc)


def _row(cid: str, n: int) -> dict:
    return {
        "scope_type": "COUNTRY",
        "scope_id": cid,
        "article_count": n,
        "positive_count": 0,
        "neutral_count": n,
        "negative_count": 0,
        "unclassified_count": 0,
        "positive_rate": 0.0 if n else None,
        "neutral_rate": 1.0 if n else None,
        "negative_rate": 0.0 if n else None,
        "stance_coverage_rate": 1.0 if n else None,
    }


def test_zero_article_monitored_country_is_kept_with_null_rates() -> None:
    rows = _country_scope_stance_rows(
        ["US", "RU", "DE", "IN", "AU"],
        [_row("IN", 18), _row("US", 11), _row("RU", 4), _row("DE", 2)],
        START,
        END,
    )
    ids = [r["scope_id"] for r in rows]
    assert ids == ["IN", "US", "RU", "DE", "AU"]
    au = rows[-1]
    assert au["article_count"] == 0
    assert au["positive_rate"] is None
    assert au["stance_coverage_rate"] is None
    assert au["article_ids"] == []


def test_reporting_rows_outside_scope_are_not_dropped() -> None:
    rows = _country_scope_stance_rows(["US"], [_row("US", 1), _row("JP", 3)], START, END)
    assert [r["scope_id"] for r in rows] == ["JP", "US"]


def test_scope_is_normalized_and_deduplicated() -> None:
    rows = _country_scope_stance_rows([" us ", "US", "au"], [], START, END)
    # Both are zero-article rows, so the tie is broken by scope_id.
    assert [r["scope_id"] for r in rows] == ["AU", "US"]
