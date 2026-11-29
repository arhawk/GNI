"""Hard rules for Key Findings: strip machine IDs/UUIDs and move negative disclaimers to uncertainties."""

from __future__ import annotations

from gni.reports.narrative.assessment_validator import (
    EvidenceBundle,
    Finding,
    NarrativeTaskOutput,
    _is_negative_disclaimer_finding,
    _sanitize_finding_prose,
    validate_task_output,
)


def test_sanitize_finding_prose_removes_uuid_and_metric_ids() -> None:
    raw = "韩国国情院否认报道（event 1e75acb9）及 metric:COUNTRY:IN 样本变化"
    cleaned = _sanitize_finding_prose(raw)
    assert "event 1e75acb9" not in cleaned
    assert "metric:COUNTRY:IN" not in cleaned
    assert "韩国国情院否认报道" in cleaned


def test_negative_disclaimer_finding_moved_to_uncertainties() -> None:
    bundle = EvidenceBundle(
        period="2026-11-29",
        report_type="daily",
        period_start="2026-11-28T16:00:00+00:00",
        period_end="2026-11-29T16:00:00+00:00",
        statistical={},
        events=[],
        articles=[],
        historical={},
        alerts={},
        evidence_hash="test_hash",
        allowed_numbers={"22", "9", "12"},
    )
    out = NarrativeTaskOutput(
        task_type="overall_situation_assessment",
        summary="当日焦点集中在台湾地方选举。",
        findings=[
            Finding(
                title="台湾地方选举结果出炉，民进党赢得9席、国民党获12席",
                conclusion="22个县市选举落幕，国台办回应称注意到有关情况（event 1e75acb9）。",
                classification="Fact",
                information_type="fact",
            ),
            Finding(
                title="负面占比小幅上升，但立场结构仍以中性为主，不构成立场转向证据",
                conclusion="样本量较小，不足以判定立场恶化。",
                classification="Observation",
                information_type="observation",
            ),
        ],
    )
    validated, report = validate_task_output(out, bundle)
    assert len(validated.findings) == 1
    assert "台湾地方选举" in validated.findings[0].title
    assert "1e75acb9" not in validated.findings[0].conclusion
    assert any("不足以判定立场恶化" in u for u in validated.uncertainties)
    assert _is_negative_disclaimer_finding("IN样本量激增，属信源集中而非立场转向")
    assert report["dropped_count"] >= 1
