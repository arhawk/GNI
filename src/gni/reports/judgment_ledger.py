"""Monthly judgment ledger: issue verifiable outlook judgments and verify them deterministically.

Design constraints:
- Verdicts are computed only from article-level counts in the report payload (V1.0 window and
  published_at basis). LLM output never decides a verdict; it only supplies the claim text and
  the signal_state that is mapped to an expected direction here.
- A judgment is machine-checkable only when it maps to a monitored subject (a country profile or a
  topic row) and has a direction. Anything else is recorded as ``unverifiable`` with an explicit reason.
- Verification is one-step: a judgment issued for period M is checked against period M+1 only.
  If M+1 was never generated, the judgment is closed as ``unverifiable`` (next_period_not_generated).
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from gni.infrastructure.models import ReportJudgmentLedger

SIGNAL_STATES = ("new", "intensifying", "persistent", "weakening", "reversal", "unconfirmed")
VERDICTS = ("supported", "revised", "refuted", "unverifiable")
PERSIST_TOLERANCE = 0.2

_SIGNAL_TO_DIRECTION: dict[str, str] = {
    "new": "up",
    "intensifying": "up",
    "weakening": "down",
    "persistent": "persist",
    "reversal": "reversal",
}


def _judgment_id(claim: str) -> str:
    norm = re.sub(r"\s+", " ", claim.strip().lower())
    return hashlib.sha256(norm.encode("utf-8")).hexdigest()[:16]


def _subject_index(payload: dict[str, Any]) -> list[dict[str, Any]]:
    sections = payload.get("sections") or {}
    subjects: list[dict[str, Any]] = []
    for row in sections.get("country_profiles") or []:
        if isinstance(row, dict) and row.get("country_id"):
            subjects.append(
                {
                    "kind": "country",
                    "id": str(row["country_id"]),
                    "this": int(row.get("article_count") or 0),
                    "prev": int(row.get("prev_month_count") or 0),
                }
            )
    for row in sections.get("topic_trends") or []:
        if isinstance(row, dict) and row.get("topic"):
            subjects.append(
                {
                    "kind": "topic",
                    "id": str(row["topic"]),
                    "this": int(row.get("this_month") or 0),
                    "prev": int(row.get("last_month") or 0),
                }
            )
    return subjects


def _match_subject(text: str, subjects: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Pick the subject whose id appears in the text. Country codes are case-sensitive whole tokens;
    topic ids are case-insensitive substrings. The longest matching id wins."""
    best: dict[str, Any] | None = None
    lowered = text.lower()
    for s in subjects:
        sid = s["id"]
        if s["kind"] == "country":
            hit = re.search(rf"(?<![A-Za-z]){re.escape(sid)}(?![A-Za-z])", text) is not None
        else:
            hit = sid.lower() in lowered
        if hit and (best is None or len(sid) > len(best["id"])):
            best = s
    return best


def extract_issued_judgments(payload: dict[str, Any]) -> list[dict[str, Any]]:
    """Map outlook signals of the current report to ledger rows (no verdict yet)."""
    assessments = payload.get("assessments") or {}
    outlook = assessments.get("outlook_assessment") or {}
    signals = (outlook.get("details") or {}).get("outlook_signals") or []
    subjects = _subject_index(payload)

    issued: list[dict[str, Any]] = []
    seen: set[str] = set()
    for sig in signals:
        if not isinstance(sig, dict):
            continue
        claim = str(sig.get("signal") or "").strip()
        if not claim:
            continue
        jid = _judgment_id(claim)
        if jid in seen:
            continue
        seen.add(jid)
        state_raw = str(sig.get("signal_state") or "unconfirmed")
        state = state_raw if state_raw in SIGNAL_STATES else "unconfirmed"
        text = " ".join(str(sig.get(k) or "") for k in ("signal", "observation_object"))
        subject = _match_subject(text, subjects)
        direction = _SIGNAL_TO_DIRECTION.get(state) if subject else None
        issued.append(
            {
                "judgment_id": jid,
                "claim": claim,
                "information_type": "forecast",
                "signal_state": state,
                "expected_window": str(sig.get("expected_time") or "")[:128] or None,
                "subject_kind": subject["kind"] if subject else None,
                "subject_id": subject["id"] if subject else None,
                "expected_direction": direction,
                "baseline_value": subject["this"] if subject else None,
                "baseline_prev": subject["prev"] if subject else None,
            }
        )
    return issued


def _evaluate(row: ReportJudgmentLedger, current: dict[str, Any] | None) -> tuple[str, str, str | None]:
    """Return (status, verdict_note, error_reason). Pure function of stored baseline and current counts."""
    if not row.subject_id or not row.expected_direction:
        return (
            "unverifiable",
            "无可机器核验的主体或方向（未映射到国家/议题，或信号状态为 unconfirmed）。",
            "not_machine_checkable",
        )
    if current is None:
        return "unverifiable", f"本期报告中未找到主体 {row.subject_id} 的计数。", "subject_absent_from_current_period"

    base = int(row.baseline_value or 0)
    now = int(current["this"])
    if base == 0:
        return "unverifiable", f"{row.subject_kind} {row.subject_id} 基线计数为 0，无法判断变化方向。", "zero_baseline"

    change_pct = (now - base) / base
    note = f"{row.subject_kind} {row.subject_id}：基线 {base} 篇 → 本期 {now} 篇（{change_pct * 100:+.1f}%）。"
    direction = row.expected_direction

    if direction == "up":
        if now > base:
            return "supported", note, None
        if now < base:
            return "refuted", note, "direction_opposite"
        return "revised", note, "no_change"

    if direction == "down":
        if now < base:
            return "supported", note, None
        if now > base:
            return "refuted", note, "direction_opposite"
        return "revised", note, "no_change"

    if direction == "persist":
        if abs(change_pct) <= PERSIST_TOLERANCE:
            return "supported", note, None
        return "revised", note, "change_exceeds_persistence_tolerance"

    if direction == "reversal":
        prior = int(row.baseline_value or 0) - int(row.baseline_prev or 0)
        if prior == 0:
            return "unverifiable", note + "上期趋势为 0，无法判断反转。", "zero_prior_trend"
        now_delta = now - base
        if now_delta * prior < 0:
            return "supported", note, None
        if now_delta == 0:
            return "revised", note, "no_change"
        return "refuted", note, "trend_not_reversed"

    return "unverifiable", note, "unknown_direction"


def record_issued_judgments(
    session: Session,
    *,
    report_type: str,
    period: str,
    period_end_date: str,
    payload: dict[str, Any],
) -> list[dict[str, Any]]:
    """Insert ledger rows for this report's outlook judgments. Existing resolved rows are never rewritten."""
    issued = extract_issued_judgments(payload)
    for j in issued:
        row = session.scalar(
            select(ReportJudgmentLedger).where(
                ReportJudgmentLedger.report_type == report_type,
                ReportJudgmentLedger.period == period,
                ReportJudgmentLedger.judgment_id == j["judgment_id"],
            )
        )
        if row is None:
            row = ReportJudgmentLedger(
                report_type=report_type,
                period=period,
                judgment_id=j["judgment_id"],
                issued_period_end=period_end_date,
                status="pending",
            )
            session.add(row)
        if row.status == "pending":
            row.claim = j["claim"]
            row.information_type = j["information_type"]
            row.signal_state = j["signal_state"]
            row.expected_window = j["expected_window"]
            row.subject_kind = j["subject_kind"]
            row.subject_id = j["subject_id"]
            row.expected_direction = j["expected_direction"]
            row.baseline_value = j["baseline_value"]
            row.baseline_prev = j["baseline_prev"]
            row.issued_period_end = period_end_date
    session.flush()
    return issued


def verify_due_judgments(
    session: Session,
    *,
    report_type: str,
    period: str,
    period_start_date: str,
    payload: dict[str, Any],
) -> list[dict[str, Any]]:
    """Verify pending judgments whose issuing window ended exactly where this period starts.

    Judgments whose next period was skipped are closed as unverifiable so they never linger.
    """
    subjects = _subject_index(payload)
    by_key = {(s["kind"], s["id"]): s for s in subjects}
    pending = session.scalars(
        select(ReportJudgmentLedger).where(
            ReportJudgmentLedger.report_type == report_type,
            ReportJudgmentLedger.status == "pending",
            ReportJudgmentLedger.issued_period_end <= period_start_date,
        )
    ).all()

    now = datetime.now(UTC)
    results: list[dict[str, Any]] = []
    for row in pending:
        if row.issued_period_end == period_start_date:
            current = by_key.get((row.subject_kind, row.subject_id)) if row.subject_kind else None
            status, note, reason = _evaluate(row, current)
        else:
            status = "unverifiable"
            note = "下一期报告未生成，无法按一步核验口径判断。"
            reason = "next_period_not_generated"
        row.status = status
        row.verdict_note = note
        row.error_reason = reason
        row.verified_period = period
        row.verified_at = now
        results.append({"judgment_id": row.judgment_id, "status": status, "error_reason": reason})
    session.flush()
    return results


def _row_to_dict(row: ReportJudgmentLedger) -> dict[str, Any]:
    return {
        "judgment_id": row.judgment_id,
        "issued_period": row.period,
        "verified_period": row.verified_period,
        "claim": row.claim,
        "information_type": row.information_type,
        "signal_state": row.signal_state,
        "expected_window": row.expected_window,
        "subject": f"{row.subject_kind}:{row.subject_id}" if row.subject_id else None,
        "expected_direction": row.expected_direction,
        "baseline_value": row.baseline_value,
        "status": row.status,
        "verdict_note": row.verdict_note,
        "error_reason": row.error_reason,
        "verified_at": row.verified_at.isoformat() if row.verified_at else None,
    }


def build_judgment_review(session: Session, *, report_type: str, period: str) -> dict[str, Any]:
    """Read-only view of the ledger for one report period (safe for GET requests)."""
    issued_rows = list(
        session.scalars(
            select(ReportJudgmentLedger).where(
                ReportJudgmentLedger.report_type == report_type,
                ReportJudgmentLedger.period == period,
            )
        ).all()
    )
    verified_rows = list(
        session.scalars(
            select(ReportJudgmentLedger).where(
                ReportJudgmentLedger.report_type == report_type,
                ReportJudgmentLedger.verified_period == period,
            )
        ).all()
    )
    counts = Counter(r.status for r in verified_rows)
    return {
        "note": (
            "上期判断的核验仅使用文章级确定性计数（V1.0 口径），LLM 不参与裁决。"
            "上升/下降按方向比较；持续按 ±20% 容差；反转与上期趋势方向相反比较；"
            "无法映射到国家/议题或方向的判断标记为 unverifiable。"
        ),
        "verified_in_period": [_row_to_dict(r) for r in verified_rows],
        "issued_in_period": [_row_to_dict(r) for r in issued_rows],
        "verified_counts": {v: counts.get(v, 0) for v in VERDICTS},
        "pending_count": sum(1 for r in issued_rows if r.status == "pending"),
    }
