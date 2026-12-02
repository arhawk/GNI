from __future__ import annotations

"""Canonical Assessment Output Coercion & 3-Layer Validator (Numeric / Evidence / Reasoning)."""

import hashlib
import re
from typing import Any, Literal

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from gni.core.contracts import RESEARCH_DOMAINS
from gni.reports.narrative.evidence import EvidenceBundle, MIN_RELIABLE_SAMPLE_N

_RESEARCH_DOMAIN_ALIASES: dict[str, str] = {
    "macroeconomy": "Macroeconomy",
    "macro": "Macroeconomy",
    "宏观经济": "Macroeconomy",
    "宏观": "Macroeconomy",
    "trade": "Trade",
    "international trade": "Trade",
    "国际贸易": "Trade",
    "贸易": "Trade",
    "industry": "Industry",
    "产业": "Industry",
    "产业竞争": "Industry",
    "行业": "Industry",
    "technology": "Technology",
    "tech": "Technology",
    "科技": "Technology",
    "科技与技术竞争": "Technology",
    "半导体与科技": "Technology",
    "半导体与科技产业": "Technology",
    "energy": "Energy",
    "能源": "Energy",
    "能源与资源": "Energy",
    "supply chain": "Supply Chain",
    "supply_chain": "Supply Chain",
    "供应链": "Supply Chain",
    "全球供应链": "Supply Chain",
    "geopolitics": "Geopolitics",
    "地缘政治": "Geopolitics",
    "地缘政治风险": "Geopolitics",
    "international relations": "International Relations",
    "international_relations": "International Relations",
    "国际关系": "International Relations",
    "外交": "International Relations",
    "regional security": "Regional Security",
    "regional_security": "Regional Security",
    "区域安全": "Regional Security",
    "安全": "Regional Security",
}

_INFO_TYPE_TO_CLASSIFICATION: dict[str, str] = {
    "fact": "Fact",
    "observation": "Fact",
    "reported_claim": "Inference",
    "interpretation": "Inference",
    "hypothesis": "Hypothesis",
    "forecast": "Outlook",
}

_CLASSIFICATION_TO_INFO_TYPE: dict[str, str] = {
    "Fact": "fact",
    "Inference": "interpretation",
    "Hypothesis": "hypothesis",
    "Outlook": "forecast",
}


def _norm_classification(value: Any) -> str:
    raw = str(value or "Inference").strip().lower()
    if raw in {"fact", "facts", "observation", "事实", "数据观察", "观察"}:
        return "Fact"
    if raw in {"hypothesis", "hypotheses", "假设", "待验证", "待验证假设"}:
        return "Hypothesis"
    if raw in {"outlook", "forecast", "展望", "条件性展望", "条件预测", "预测"}:
        return "Outlook"
    return "Inference"


def _norm_information_type(value: Any, *, classification_hint: str | None = None) -> str:
    if value is None or str(value).strip() == "":
        if classification_hint:
            return _CLASSIFICATION_TO_INFO_TYPE.get(classification_hint, "interpretation")
        return "interpretation"
    raw = str(value).strip().lower().replace("-", "_")
    if raw in {"fact", "facts", "事实", "可验证事实"}:
        return "fact"
    if raw in {"reported_claim", "reported claim", "claim", "报道转述", "媒体声称", "引述观点", "表态"}:
        return "reported_claim"
    if raw in {"observation", "数据观察", "现象观察", "观察"}:
        return "observation"
    if raw in {"interpretation", "inference", "分析推断", "证据解释", "解释"}:
        return "interpretation"
    if raw in {"hypothesis", "hypotheses", "假设", "待验证", "待验证假设"}:
        return "hypothesis"
    if raw in {"forecast", "outlook", "展望", "条件性展望", "条件预测", "预测"}:
        return "forecast"
    if classification_hint:
        return _CLASSIFICATION_TO_INFO_TYPE.get(classification_hint, "interpretation")
    return "interpretation"


def _norm_confidence(value: Any) -> str:
    raw = str(value or "medium").strip().lower()
    if raw in {"high", "高"}:
        return "high"
    if raw in {"low", "低"}:
        return "low"
    if raw in {"unassessed", "unknown", "未评估", "无法评估"}:
        return "unassessed"
    return "medium"


def _norm_importance(value: Any) -> str:
    raw = str(value or "medium").strip().lower()
    if raw in {"high", "高", "critical"}:
        return "high"
    if raw in {"low", "低"}:
        return "low"
    return "medium"


def _norm_signal_state(value: Any) -> str:
    raw = str(value or "unconfirmed").strip().lower().replace("-", "_")
    mapping = {
        "new": "new",
        "新增": "new",
        "新出现": "new",
        "intensifying": "intensifying",
        "escalating": "intensifying",
        "持续增强": "intensifying",
        "增强": "intensifying",
        "persistent": "persistent",
        "ongoing": "persistent",
        "持续存在": "persistent",
        "持续": "persistent",
        "weakening": "weakening",
        "fading": "weakening",
        "逐渐减弱": "weakening",
        "减弱": "weakening",
        "reversal": "reversal",
        "reversed": "reversal",
        "方向反转": "reversal",
        "出现方向性变化": "reversal",
        "unconfirmed": "unconfirmed",
        "尚未确认": "unconfirmed",
        "待确认": "unconfirmed",
    }
    return mapping.get(raw, "unconfirmed")


def _norm_time_certainty(value: Any) -> str:
    raw = str(value or "undated").strip().lower().replace("-", "_")
    if raw in {"confirmed_date", "confirmed", "fixed", "已确定时间", "确定日期"}:
        return "confirmed_date"
    if raw in {"expected_window", "expected", "estimated", "预计时间", "预期窗口"}:
        return "expected_window"
    return "undated"


def _norm_research_domains(value: Any) -> list[str]:
    raw_items = _ensure_str_list(value)
    valid_set = set(RESEARCH_DOMAINS)
    out: list[str] = []
    for item in raw_items:
        if item in valid_set:
            canon = item
        else:
            canon = _RESEARCH_DOMAIN_ALIASES.get(item.strip().lower(), "")
        if canon and canon not in out:
            out.append(canon)
    return out


def _stable_finding_id(title: str, conclusion: str) -> str:
    digest = hashlib.sha256(f"{title.strip()}|{conclusion.strip()}".encode("utf-8")).hexdigest()[:12]
    return f"fnd_{digest}"


def _norm_ref_type(value: Any) -> str:
    raw = str(value or "article").strip().lower()
    if raw in {"metric", "stat", "snapshot", "kpi"}:
        return "metric"
    if raw in {"event", "story"}:
        return "event"
    if raw in {"alert", "signal"}:
        return "alert"
    return "article"


def _norm_persistence(value: Any) -> str:
    raw = str(value or "insufficient_history").strip().lower()
    if raw in {"short_term", "short", "短期", "短期波动"}:
        return "short_term"
    if raw in {"ongoing", "sustained", "persistent", "持续", "持续趋势"}:
        return "ongoing"
    return "insufficient_history"


def _ensure_str_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        s = value.strip()
        return [s] if s else []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return [str(value).strip()]


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: Literal["metric", "article", "event", "alert"] = "article"
    ref_id: str
    label: str = ""
    url: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _coerce_from_str(cls, data: Any) -> Any:
        if isinstance(data, str):
            raw = data.strip()
            if raw.startswith("metric:"):
                return {"type": "metric", "ref_id": raw, "label": raw}
            for prefix in ("article:", "event:", "alert:"):
                if raw.startswith(prefix):
                    kind = prefix[:-1]
                    rid = raw[len(prefix) :].strip()
                    return {"type": kind, "ref_id": rid, "label": rid}
            return {"type": "article", "ref_id": raw, "label": raw}
        return data

    @field_validator("type", mode="before")
    @classmethod
    def _v_type(cls, v: Any) -> str:
        return _norm_ref_type(v)

    @field_validator("ref_id", mode="before")
    @classmethod
    def _v_ref_id(cls, v: Any) -> str:
        return str(v or "").strip()


class FindingObservation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: str = ""
    time_window: dict[str, Any] = Field(default_factory=dict)
    metrics: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _coerce_str(cls, data: Any) -> Any:
        if isinstance(data, str):
            return {"description": data.strip()}
        return data

    @field_validator("metrics", mode="before")
    @classmethod
    def _v_metrics(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class FindingContext(BaseModel):
    model_config = ConfigDict(extra="ignore")

    baseline: str = ""
    historical_comparison: str = ""

    @model_validator(mode="before")
    @classmethod
    def _coerce_str(cls, data: Any) -> Any:
        if isinstance(data, str):
            return {"historical_comparison": data.strip()}
        return data


class FindingInterpretation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    description: str = ""
    supporting_evidence: list[str] = Field(default_factory=list)
    alternative_explanations: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _coerce_str(cls, data: Any) -> Any:
        if isinstance(data, str):
            return {"description": data.strip()}
        return data

    @field_validator("supporting_evidence", "alternative_explanations", mode="before")
    @classmethod
    def _v_lists(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class ResearchRelevance(BaseModel):
    model_config = ConfigDict(extra="ignore")

    domains: list[str] = Field(default_factory=list)
    relevance_explanation: str = ""
    transmission_channels: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _coerce_input(cls, data: Any) -> Any:
        if isinstance(data, str):
            s = data.strip()
            if not s or s.lower() == "unassessed":
                return {"domains": [], "relevance_explanation": "", "transmission_channels": ["Unassessed"]}
            return {"domains": [], "relevance_explanation": s, "transmission_channels": []}
        if isinstance(data, dict):
            d = dict(data)
            if "transmission_channel" in d and "transmission_channels" not in d:
                d["transmission_channels"] = d["transmission_channel"]
            if "explanation" in d and "relevance_explanation" not in d:
                d["relevance_explanation"] = d["explanation"]
            return d
        return data

    @field_validator("domains", mode="before")
    @classmethod
    def _v_domains(cls, v: Any) -> list[str]:
        return _norm_research_domains(v)

    @field_validator("transmission_channels", mode="before")
    @classmethod
    def _v_channels(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class Finding(BaseModel):
    model_config = ConfigDict(extra="ignore")

    finding_id: str = ""
    title: str
    conclusion: str
    importance: Literal["high", "medium", "low"] = "medium"
    classification: Literal["Fact", "Inference", "Hypothesis", "Outlook"] = "Inference"
    information_type: Literal[
        "fact", "reported_claim", "observation", "interpretation", "hypothesis", "forecast"
    ] = "interpretation"
    observation: FindingObservation | None = None
    context: FindingContext | None = None
    interpretation: FindingInterpretation | None = None
    research_relevance: ResearchRelevance | None = None
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    supporting_metrics: list[str] = Field(default_factory=list)
    counter_evidence: list[EvidenceRef] = Field(default_factory=list)
    reasoning: str = ""
    confidence: Literal["high", "medium", "low", "unassessed"] = "medium"
    confidence_basis: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    watch_items: list[str] = Field(default_factory=list)
    needs_review: bool = False
    validation_notes: list[str] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _sync_info_type_and_id(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        raw_info = d.get("information_type")
        raw_cls = d.get("classification")
        if raw_info is not None and str(raw_info).strip() != "":
            norm_info = _norm_information_type(raw_info)
            d["information_type"] = norm_info
            # Keep classification aligned with explicit information_type
            d["classification"] = _INFO_TYPE_TO_CLASSIFICATION[norm_info]
        else:
            norm_cls = _norm_classification(raw_cls)
            d["classification"] = norm_cls
            d["information_type"] = _CLASSIFICATION_TO_INFO_TYPE.get(norm_cls, "interpretation")
        if not str(d.get("finding_id") or "").strip():
            d["finding_id"] = _stable_finding_id(str(d.get("title") or ""), str(d.get("conclusion") or ""))
        return d

    @field_validator("importance", mode="before")
    @classmethod
    def _v_imp(cls, v: Any) -> str:
        return _norm_importance(v)

    @field_validator("classification", mode="before")
    @classmethod
    def _v_cls(cls, v: Any) -> str:
        return _norm_classification(v)

    @field_validator("information_type", mode="before")
    @classmethod
    def _v_info_type(cls, v: Any) -> str:
        return _norm_information_type(v)

    @field_validator("confidence", mode="before")
    @classmethod
    def _v_conf(cls, v: Any) -> str:
        return _norm_confidence(v)

    @field_validator(
        "limitations",
        "validation_notes",
        "supporting_metrics",
        "confidence_basis",
        "watch_items",
        mode="before",
    )
    @classmethod
    def _v_str_list(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class EventInterpretation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    event_id: str
    title: str
    background: str = ""
    what_happened: str = ""
    event_actual_changes: str = ""
    coverage_attention_changes: str = ""
    country_followup_timing: str = ""
    country_differences: str = ""
    country_angles: list[dict[str, str]] = Field(default_factory=list)
    media_viewpoints: list[str] = Field(default_factory=list)
    current_status: str = ""
    why_it_matters: str = ""
    research_relevance: ResearchRelevance | None = None
    counter_evidence: list[EvidenceRef] = Field(default_factory=list)
    what_to_monitor: list[str] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low", "unassessed"] = "medium"
    confidence_basis: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    needs_review: bool = False

    @field_validator("confidence", mode="before")
    @classmethod
    def _v_conf(cls, v: Any) -> str:
        return _norm_confidence(v)

    @field_validator("media_viewpoints", "what_to_monitor", "limitations", "confidence_basis", mode="before")
    @classmethod
    def _v_lists(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)

    @field_validator("country_angles", mode="before")
    @classmethod
    def _v_country_angles(cls, v: Any) -> Any:
        # 模型可能返回 dict 列表、字符串列表或 None；统一为 {country_id, angle} 结构
        if not v:
            return []
        if isinstance(v, dict):
            v = [v]
        if not isinstance(v, list):
            return []
        out: list[dict[str, str]] = []
        for item in v:
            if isinstance(item, str) and item.strip():
                out.append({"country_id": "", "angle": item.strip()})
            elif isinstance(item, dict):
                out.append(
                    {
                        "country_id": str(item.get("country_id") or item.get("country") or "").strip().upper(),
                        "angle": str(item.get("angle") or item.get("text") or "").strip(),
                    }
                )
        return out


class TopicTrendItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    topic_id: str
    topic_label: str = ""
    attention_change: str = ""
    stance_change: str = ""
    topic_structure_change: str = ""
    drivers: list[str] = Field(default_factory=list)
    persistence: Literal["short_term", "ongoing", "insufficient_history"] = "insufficient_history"
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low", "unassessed"] = "medium"
    limitations: list[str] = Field(default_factory=list)
    needs_review: bool = False

    @model_validator(mode="before")
    @classmethod
    def _coerce_aliases(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        if not d.get("topic_label") and d.get("topic_name"):
            d["topic_label"] = str(d["topic_name"])
        if not d.get("attention_change") and d.get("trend_interpretation"):
            d["attention_change"] = str(d["trend_interpretation"])
        if not d.get("stance_change") and d.get("stance_pattern"):
            d["stance_change"] = str(d["stance_pattern"])
        return d

    @field_validator("persistence", mode="before")
    @classmethod
    def _v_pers(cls, v: Any) -> str:
        return _norm_persistence(v)

    @field_validator("confidence", mode="before")
    @classmethod
    def _v_conf(cls, v: Any) -> str:
        return _norm_confidence(v)

    @field_validator("drivers", "limitations", mode="before")
    @classmethod
    def _v_lists(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class CountryFrameEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")

    country_id: str
    main_frame: str = ""
    unique_angle: str = ""
    sample_note: str = ""
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)


class CrossCountryItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    subject_type: Literal["event", "topic", "overall"] = "topic"
    subject_id: str = ""
    subject_label: str = ""
    common_focus: str = ""
    country_frames: list[CountryFrameEntry] = Field(default_factory=list)
    major_differences: str = ""
    emerging_or_shifting: str = ""
    insufficient_sample_countries: list[str] = Field(default_factory=list)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low", "unassessed"] = "medium"
    needs_review: bool = False

    @model_validator(mode="before")
    @classmethod
    def _coerce_country_comparison_shape(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        d = dict(data)
        # Support flat country_comparisons shape: {country_id, focus_topics, attitude_summary, key_narratives, difference_vs_global, sample_warning}
        if d.get("country_id") and not d.get("subject_id"):
            cid = str(d["country_id"]).strip()
            d["subject_type"] = "overall"
            d["subject_id"] = cid
            d["subject_label"] = d.get("subject_label") or cid
            if not d.get("common_focus") and d.get("focus_topics"):
                d["common_focus"] = "、".join(_ensure_str_list(d["focus_topics"]))
            if not d.get("major_differences") and d.get("difference_vs_global"):
                d["major_differences"] = str(d["difference_vs_global"])
            if not d.get("country_frames"):
                frame_txt = str(d.get("attitude_summary") or "")
                nar_txt = "；".join(_ensure_str_list(d.get("key_narratives")))
                d["country_frames"] = [
                    {
                        "country_id": cid,
                        "main_frame": frame_txt or nar_txt,
                        "unique_angle": nar_txt if frame_txt else "",
                        "sample_note": str(d.get("sample_warning") or ""),
                    }
                ]
        return d

    @field_validator("subject_type", mode="before")
    @classmethod
    def _v_stype(cls, v: Any) -> str:
        raw = str(v or "topic").strip().lower()
        return raw if raw in {"event", "topic", "overall"} else "topic"

    @field_validator("confidence", mode="before")
    @classmethod
    def _v_conf(cls, v: Any) -> str:
        return _norm_confidence(v)

    @field_validator("insufficient_sample_countries", mode="before")
    @classmethod
    def _v_insufficient(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class NarrativeShiftItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    narrative_theme: str = ""
    direction: str = ""
    countries: list[str] = Field(default_factory=list)
    summary: str = ""
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low", "unassessed"] = "medium"
    limitations: list[str] = Field(default_factory=list)
    needs_review: bool = False

    @field_validator("confidence", mode="before")
    @classmethod
    def _v_conf(cls, v: Any) -> str:
        return _norm_confidence(v)

    @field_validator("countries", "limitations", mode="before")
    @classmethod
    def _v_lists(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class StanceInterpretation(BaseModel):
    model_config = ConfigDict(extra="ignore")

    scope_type: str = "GLOBAL"
    scope_id: str = "ALL"
    scope_label: str = ""
    rate_vs_count_note: str = ""
    drivers: list[str] = Field(default_factory=list)
    coverage_limitation: str = ""
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    confidence: Literal["high", "medium", "low", "unassessed"] = "medium"
    needs_review: bool = False

    @field_validator("confidence", mode="before")
    @classmethod
    def _v_conf(cls, v: Any) -> str:
        return _norm_confidence(v)

    @field_validator("drivers", mode="before")
    @classmethod
    def _v_drivers(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class OutlookSignal(BaseModel):
    model_config = ConfigDict(extra="ignore")

    signal: str
    observation_object: str = ""
    signal_state: Literal[
        "new", "intensifying", "persistent", "weakening", "reversal", "unconfirmed"
    ] = "unconfirmed"
    time_certainty: Literal["confirmed_date", "expected_window", "undated"] = "undated"
    expected_time: str = ""
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    trigger_metrics: list[str] = Field(default_factory=list)
    reasoning: str = ""
    confidence: Literal["high", "medium", "low", "unassessed"] = "medium"
    what_to_monitor: list[str] = Field(default_factory=list)
    potential_trigger: str = ""
    invalidation_condition: str = ""
    alternative_explanation: str = ""
    alternative_scenario: str = ""
    research_relevance: ResearchRelevance | None = None
    uncertainty: str = ""
    needs_review: bool = False

    @field_validator("signal_state", mode="before")
    @classmethod
    def _v_sig_state(cls, v: Any) -> str:
        return _norm_signal_state(v)

    @field_validator("time_certainty", mode="before")
    @classmethod
    def _v_time_cert(cls, v: Any) -> str:
        return _norm_time_certainty(v)

    @field_validator("confidence", mode="before")
    @classmethod
    def _v_conf(cls, v: Any) -> str:
        return _norm_confidence(v)

    @field_validator("what_to_monitor", "trigger_metrics", mode="before")
    @classmethod
    def _v_mon(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


class NarrativeTaskOutput(BaseModel):
    """Unified structured analysis task output across Tasks A-F and Daily/Weekly/Monthly."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)

    task_type: str
    report_type: Literal["daily", "weekly", "monthly"] = "daily"
    status: Literal["completed", "degraded", "needs_review", "failed", "insufficient_data"] = "completed"
    summary: str = ""
    findings: list[Finding] = Field(default_factory=list)
    important_changes: list[str] = Field(default_factory=list)
    main_drivers: list[str] = Field(default_factory=list)
    event_interpretations: list[EventInterpretation] = Field(default_factory=list)
    topic_trends: list[TopicTrendItem] = Field(
        default_factory=list,
        validation_alias=AliasChoices("topic_trends", "topic_deep_dives"),
    )
    cross_country: list[CrossCountryItem] = Field(
        default_factory=list,
        validation_alias=AliasChoices("cross_country", "country_comparisons", "cross_country_comparisons"),
    )
    narrative_shifts: list[NarrativeShiftItem] = Field(default_factory=list)
    stance_analyses: list[StanceInterpretation] = Field(
        default_factory=list,
        validation_alias=AliasChoices("stance_analyses", "stance_observations"),
    )
    outlook_signals: list[OutlookSignal] = Field(default_factory=list)
    uncertainties: list[str] = Field(default_factory=list)
    follow_up_questions: list[str] = Field(default_factory=list)
    meta: dict[str, Any] = Field(default_factory=dict)

    @field_validator(
        "important_changes",
        "main_drivers",
        "uncertainties",
        "follow_up_questions",
        mode="before",
    )
    @classmethod
    def _v_lists(cls, v: Any) -> list[str]:
        return _ensure_str_list(v)


# ==================== 3-Layer Numeric / Evidence / Reasoning Validator ====================

"""3-Layer Report Narrative Validator (Numeric / Evidence / Reasoning).

Enforces GNI Section 8 rules:
- 8.1 Numeric Validation: reject/downgrade statistics not present in deterministic EvidenceBundle.
- 8.2 Evidence Validation: verify every article_id, event_id, metric_ref_id, alert_id, and URL
      against DB-backed EvidenceBundle; Facts must have >= 1 valid evidence ref.
- 8.3 Reasoning Validation: catch forbidden conflations (volume=stance, media=official stance,
      quoted speaker=media stance, event_time=published_at, causation overclaim, Hypothesis as Fact,
      low-sample overconfidence).

On violation, never fabricates content — downgrades, drops ungrounded items, or marks needs_review.
"""


# Numeric token pattern: captures numbers & percentages (skips pure 4-digit years 2020-2035)
_NUM_RE = re.compile(r"(?<![A-Za-z0-9_/-])(\d+(?:\.\d+)?)(%)?")

# 8.3 Reasoning rule patterns: (code, compiled_regex, severity, explanation)
_REASONING_RULES: list[tuple[str, re.Pattern[str], str, str]] = [
    (
        "composite_score_claim",
        re.compile(r"(对华总分|综合舆情指数|对华总评分|综合情感分)"),
        "drop",
        "禁止输出未经验证的综合舆情评分或对华总分",
    ),
    (
        "media_as_official_stance",
        re.compile(
            r"(?<!并非)(?<!不是)(?<!不代表)(?<!非)(国家官方立场(?:已|是|转向)|代表(?:该国|全民)?民意|全民舆论(?:已|转向)|政府真实意图(?:是|为))"
        ),
        "downgrade",
        "不得将媒体样本表述为国家官方立场、政府真实意图或全民民意",
    ),
    (
        "volume_as_attitude",
        re.compile(
            r"(报道量(?:增长|上升|增加|激增)[^。；\n]{0,12}(?:说明|表明|意味着|等于)[^。；\n]{0,10}(?:立场|态度)(?:恶化|转负|变差))"
        ),
        "downgrade",
        "不得将报道量变化直接写成对华立场或态度恶化",
    ),
    (
        "quoted_as_media_stance",
        re.compile(r"(?:引述|受访者|被引用人物)(?:的)?观点(?:直接)?(?:代表|等同于|即)(?:该)?媒体立场"),
        "downgrade",
        "不得将被引用人物观点直接写成媒体自身立场",
    ),
    (
        "time_confusion",
        re.compile(r"(发布时间(?:即|等于)事件发生时间|首次发现(?:即|等于)当日新发生)"),
        "downgrade",
        "不得混淆事件发生时间、文章发布时间与首次发现时间",
    ),
    (
        "causation_overclaim",
        re.compile(r"(直接证明了?因果|必然导致|决定性地造成|毫无疑问地引发)"),
        "downgrade",
        "不得将相关性直接写成绝对因果关系",
    ),
    (
        "coordinated_propagation_overclaim",
        re.compile(r"(?<!并非)(?<!不构成)(?<!不能推断)(?<!并非存在)(存在协调传播|证实了?协调传播|有组织的协同炒作|统一协调宣传)"),
        "downgrade",
        "不得仅因多国媒体同时报道或叙事相似就认定存在协调传播",
    ),
    (
        "volume_as_real_risk",
        re.compile(r"(负面报道(?:数量)?(?:增加|上升|增多)[^。；\n]{0,14}(?:说明|意味着|等同于|证明)[^。；\n]{0,12}(?:现实|实际|战略|政策)风险(?:上升|加剧|恶化))"),
        "downgrade",
        "不得将负面报道数量增加直接等同于现实世界战略风险上升",
    ),
    (
        "policy_not_enacted_overclaim",
        re.compile(
            r"(?<!并非)(?<!不代表)(?:据报道|媒体(?:称|报道)|官员表态|消息人士称)[^。；\n]{0,16}(?:表明|证明|意味着|等同于)[^。；\n]{0,12}(?:政策已正式生效|法案已正式实施|关税已正式落地|政策已经实施)"
        ),
        "downgrade",
        "不得将媒体报道或官员表态直接写成正式政策已生效",
    ),
    (
        "economic_impact_overclaim",
        re.compile(
            r"(?<!并非)(?<!无法判断)(?:报道量|负面报道|舆论关注|媒体立场)[^。；\n]{0,14}(?:将必然|直接导致|证明了?|表明|意味着)[^。；\n]{0,14}(?:企业利润下滑|股价下跌|市场下跌|经济衰退|宏观经济下行|实际经济损失)"
        ),
        "downgrade",
        "不得将媒体报道或潜在研究关联直接写成已发生的企业盈利、股价或宏观经济影响",
    ),
]

_CERTAINTY_RE = re.compile(r"(必然发生|一定会|肯定将|已成定局|毫无疑问将)")
_REPORTED_CLAIM_RE = re.compile(
    r"(据[^，。；\n]{1,12}报道|媒体(?:称|报道称)|(?:官员|消息人士|知情人士|受访者|分析师)(?:称|表示|透露)|声称|宣称)"
)
_CONDITIONAL_HINTS = ("若", "如果", "可能", "或", "待观察", "有待", "取决于", "需关注", "潜在", "假设")


def _is_allowed_number(num_str: str, is_pct: bool, allowed: set[str]) -> bool:
    if num_str in allowed:
        return True
    try:
        val = float(num_str)
    except ValueError:
        return True
    # Allow calendar years 2020-2035 or tiny integers 0-9 (unless explicitly a % rate)
    if not is_pct and (2020 <= val <= 2035 or (val.is_integer() and 0 <= val <= 9)):
        return True
    # Allow 1-decimal or integer rounded forms present in allowlist
    for candidate in (f"{val:.1f}", f"{val:.2f}", str(int(round(val)))):
        if candidate in allowed:
            return True
    if is_pct:
        # e.g. 25% when 0.25 or 25.0 is allowed
        ratio = val / 100.0
        for candidate in (f"{ratio:.2f}", f"{ratio:.4f}", f"{val:.1f}", str(int(round(val)))):
            if candidate in allowed:
                return True
    return False


def _find_ungrounded_numbers(text: str, allowed: set[str]) -> list[str]:
    if not text:
        return []
    # Mask ISO dates like 2026-11-26 and times 12:30 before scanning
    cleaned = re.sub(r"\b\d{4}-\d{1,2}-\d{1,2}(?:[T ]\d{2}:\d{2}(?::\d{2})?)?\b", " ", text)
    cleaned = re.sub(r"\bV\d+(?:\.\d+)?\b", " ", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?:近|过去)\s*(?:[3467]|14|30)\s*(?:日|天|周|个月|月)", " ", cleaned)
    cleaned = re.sub(r"\b(?:15|9|4)\s*(?:个|大)?(?:议题|大板块|板块|领域|维度)\b", " ", cleaned)
    bad: list[str] = []
    for m in _NUM_RE.finditer(cleaned):
        num_str, pct = m.group(1), bool(m.group(2))
        if not _is_allowed_number(num_str, pct, allowed):
            tok = f"{num_str}{'%' if pct else ''}"
            if tok not in bad:
                bad.append(tok)
    return bad


def _filter_evidence_refs(
    refs: list[EvidenceRef],
    bundle: EvidenceBundle,
    issues: list[str],
    context: str,
    *,
    normalization_notes: list[str] | None = None,
) -> list[EvidenceRef]:
    valid: list[EvidenceRef] = []
    seen: set[tuple[str, str]] = set()
    ev_id_map = getattr(bundle, "evidence_id_to_article_id", None) or {}
    allowed_narratives = getattr(bundle, "allowed_narrative_ids", None) or set()

    for ref in refs:
        rid = (ref.ref_id or "").strip()
        if not rid:
            issues.append(f"{context}: empty evidence ref_id removed")
            continue
        ok = False
        url = None
        eff_type = ref.type
        eff_rid = rid

        # Map package-issued evidence_id cleanly back to its real article_id
        if rid in ev_id_map:
            eff_type = "article"
            eff_rid = ev_id_map[rid]
            ok = True
            url = bundle.article_url_map.get(eff_rid)
        elif eff_type == "article":
            if rid in bundle.allowed_article_ids:
                ok = True
                url = bundle.article_url_map.get(rid)
            elif rid in bundle.allowed_event_ids:
                eff_type = "event"
                ok = True
            elif rid in bundle.allowed_alert_ids or rid in allowed_narratives:
                eff_type = "alert"
                ok = True
            elif rid in bundle.allowed_metric_ids:
                eff_type = "metric"
                ok = True
        elif eff_type == "event":
            if rid in bundle.allowed_event_ids:
                ok = True
            elif rid in bundle.allowed_article_ids:
                eff_type = "article"
                ok = True
                url = bundle.article_url_map.get(rid)
        elif eff_type == "metric":
            if rid in bundle.allowed_metric_ids:
                ok = True
        elif eff_type == "alert":
            if rid in bundle.allowed_alert_ids or rid in allowed_narratives:
                ok = True

        if not ok:
            issues.append(f"{context}: invalid {ref.type} ref_id '{rid}' removed")
            continue

        # Never trust LLM-invented URLs; normalize silently using canonical DB URL
        if ref.url and ref.url not in bundle.allowed_urls:
            if normalization_notes is not None:
                normalization_notes.append(f"{context}: unverified URL normalized on ref '{eff_rid}'")

        key = (eff_type, eff_rid)
        if key not in seen:
            seen.add(key)
            valid.append(
                EvidenceRef(
                    type=eff_type,
                    ref_id=eff_rid,
                    label=ref.label or eff_rid,
                    url=url,
                )
            )
    return valid


def _check_reasoning_text(text: str) -> list[tuple[str, str, str]]:
    hits: list[tuple[str, str, str]] = []
    if not text:
        return hits
    for code, pat, sev, msg in _REASONING_RULES:
        if pat.search(text):
            hits.append((code, sev, msg))
    return hits


def _research_relevance_blob(rr: ResearchRelevance | None) -> str:
    if rr is None:
        return ""
    return f"{rr.relevance_explanation} {' '.join(rr.transmission_channels)}".strip()


_MACHINE_ID_RE = re.compile(r"[（(]\s*event\s+[0-9a-f]{6,}\s*[）)]|\bmetric:[A-Z0-9_:-]+", re.IGNORECASE)
_NEGATIVE_DISCLAIMER_TITLE_RE = re.compile(
    r"不构成立场转向|不宜判定立场恶化|无显著变化|样本不足|暂难(评估|判定)|难以(判定|评估)|不足以判定|不足以支撑|不宜(判定|比较|解读)|属信源集中而非立场转向"
)


def _sanitize_finding_prose(text: str) -> str:
    """Strip internal machine IDs / UUIDs from human-facing finding prose."""
    if not text:
        return text
    cleaned = _MACHINE_ID_RE.sub("", text)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def _is_negative_disclaimer_finding(title: str) -> bool:
    """Detect pure negative/disclaimer boilerplate that must live in uncertainties, not Key Findings."""
    return bool(_NEGATIVE_DISCLAIMER_TITLE_RE.search(title or ""))


def validate_task_output(
    output: NarrativeTaskOutput,
    bundle: EvidenceBundle,
) -> tuple[NarrativeTaskOutput, dict[str, Any]]:
    """Run 3-layer validation on a single task output. Mutates a copy and returns (validated, report)."""
    out = output.model_copy(deep=True)
    numeric_issues: list[str] = []
    evidence_issues: list[str] = []
    reasoning_issues: list[str] = []
    normalization_notes: list[str] = []
    dropped_count = 0
    downgraded_count = 0

    low_global = bundle.global_article_count < MIN_RELIABLE_SAMPLE_N
    has_low_scopes = bool(bundle.low_sample_scopes)

    # Check top-level summary, important_changes, main_drivers
    sum_bad_nums = _find_ungrounded_numbers(out.summary, bundle.allowed_numbers)
    if sum_bad_nums:
        numeric_issues.append(f"summary: ungrounded numbers {sum_bad_nums}")
    for code, sev, msg in _check_reasoning_text(out.summary):
        reasoning_issues.append(f"summary[{code}]: {msg}")
        if sev == "drop":
            out.summary = ""
    for list_name, items in (("important_changes", out.important_changes), ("main_drivers", out.main_drivers)):
        for i, txt in enumerate(items):
            bnums = _find_ungrounded_numbers(txt, bundle.allowed_numbers)
            if bnums:
                numeric_issues.append(f"{list_name}[{i}]: ungrounded numbers {bnums}")
            for code, _, msg in _check_reasoning_text(txt):
                reasoning_issues.append(f"{list_name}[{i}][{code}]: {msg}")

    # 1. Validate findings (with dedup + 6-type epistemic guards + counter_evidence check)
    kept_findings: list[Finding] = []
    seen_finding_titles: set[str] = set()
    for idx, f in enumerate(out.findings):
        ctx = f"finding[{idx}]"
        # Hard rule: strip internal machine IDs / UUIDs from human-facing prose.
        f.title = _sanitize_finding_prose(f.title)
        f.conclusion = _sanitize_finding_prose(f.conclusion)
        f.reasoning = _sanitize_finding_prose(f.reasoning)
        if f.observation and f.observation.description:
            f.observation.description = _sanitize_finding_prose(f.observation.description)
        if f.interpretation and f.interpretation.description:
            f.interpretation.description = _sanitize_finding_prose(f.interpretation.description)

        # Hard rule: filter pure negative/disclaimer boilerplate from Key Findings
        # (keep at least 1 finding if all are disclaimers).
        if _is_negative_disclaimer_finding(f.title) and len(out.findings) > 1:
            normalization_notes.append(
                f"{ctx}: negative/disclaimer finding '{f.title}' moved out of key findings"
            )
            if f.conclusion and f.conclusion not in out.uncertainties:
                out.uncertainties.append(f.conclusion)
            dropped_count += 1
            continue

        norm_title = re.sub(r"\s+", " ", (f.title or "").strip().lower())
        if norm_title and norm_title in seen_finding_titles:
            normalization_notes.append(f"{ctx}: duplicate finding '{f.title}' deduplicated")
            dropped_count += 1
            continue
        if norm_title:
            seen_finding_titles.add(norm_title)

        f.evidence_refs = _filter_evidence_refs(
            f.evidence_refs, bundle, evidence_issues, ctx, normalization_notes=normalization_notes
        )
        if f.counter_evidence:
            f.counter_evidence = _filter_evidence_refs(
                f.counter_evidence,
                bundle,
                evidence_issues,
                f"{ctx}.counter_evidence",
                normalization_notes=normalization_notes,
            )

        obs_txt = f.observation.description if f.observation else ""
        ctx_txt = f"{f.context.baseline} {f.context.historical_comparison}" if f.context else ""
        interp_txt = f.interpretation.description if f.interpretation else ""
        rr_txt = _research_relevance_blob(f.research_relevance)
        blob = f"{f.title} {f.conclusion} {f.reasoning} {obs_txt} {ctx_txt} {interp_txt} {rr_txt}"
        bad_nums = _find_ungrounded_numbers(blob, bundle.allowed_numbers)
        r_hits = _check_reasoning_text(blob)

        should_drop = any(sev == "drop" for _, sev, _ in r_hits)
        if should_drop:
            for code, _, msg in r_hits:
                reasoning_issues.append(f"{ctx}[{code}]: {msg} (dropped)")
            dropped_count += 1
            continue

        if bad_nums:
            numeric_issues.append(f"{ctx}: ungrounded numbers {bad_nums}")
            f.needs_review = True
            f.validation_notes.append(f"未在确定性统计中核验的数字: {', '.join(bad_nums)}")
            if len(bad_nums) >= 3 and not f.evidence_refs:
                dropped_count += 1
                out.uncertainties.append(f"已剔除未核验数字结论：{f.title}")
                continue
            if f.classification == "Fact":
                f.classification = "Inference"
                if f.information_type == "fact":
                    f.information_type = "interpretation"
                downgraded_count += 1

        if (f.classification == "Fact" or f.information_type in {"fact", "observation"}) and not f.evidence_refs:
            evidence_issues.append(f"{ctx}: Fact missing valid evidence_refs -> downgraded to Hypothesis")
            f.classification = "Hypothesis"
            f.information_type = "hypothesis"
            f.confidence = "low"
            f.needs_review = True
            f.validation_notes.append("缺少有效证据引用，已从 Fact 降级为 Hypothesis")
            downgraded_count += 1

        # Reported claim labeled as Fact -> downgrade to reported_claim
        if f.information_type == "fact" and _REPORTED_CLAIM_RE.search(f.conclusion):
            reasoning_issues.append(f"{ctx}[reported_claim_as_fact]: Reported media/official claim labeled as Fact")
            f.information_type = "reported_claim"
            f.classification = "Inference"
            f.needs_review = True
            f.validation_notes.append("结论属于媒体或受访者转述，已从 Fact 降级为 Reported Claim")
            downgraded_count += 1

        for code, _, msg in r_hits:
            reasoning_issues.append(f"{ctx}[{code}]: {msg}")
            f.needs_review = True
            f.validation_notes.append(msg)
            if f.classification == "Fact":
                f.classification = "Inference"
                if f.information_type == "fact":
                    f.information_type = "interpretation"
                downgraded_count += 1

        if (f.classification == "Hypothesis" or f.information_type in {"hypothesis", "forecast"}) and _CERTAINTY_RE.search(
            f.conclusion
        ):
            reasoning_issues.append(f"{ctx}[hypothesis_as_certainty]: Hypothesis/Forecast uses absolute certainty phrasing")
            f.needs_review = True
            f.validation_notes.append("假设/预测性结论使用了绝对化表述，已标记复核")

        if low_global and f.confidence == "high":
            f.confidence = "low"
            downgraded_count += 1
            if not any("样本" in lim for lim in f.limitations):
                f.limitations.append(f"当期全球样本量较小 (n={bundle.global_article_count})，结论强度已自动下调")
        elif f.confidence == "high" and not f.confidence_basis and len(f.evidence_refs) < 2:
            f.confidence = "medium"
            downgraded_count += 1
            normalization_notes.append(f"{ctx}: high confidence without multi-source basis downgraded to medium")
            f.validation_notes.append("高置信度缺少多来源依据或 confidence_basis，已自动下调为 medium")
        elif has_low_scopes and f.confidence == "high" and not f.limitations:
            f.limitations.append("部分国家或议题存在低样本或低立场覆盖率限制")

        kept_findings.append(f)
    out.findings = kept_findings

    # 2. Validate event interpretations (with event_id dedup + counter_evidence & research_relevance check)
    kept_events: list[EventInterpretation] = []
    seen_event_ids: set[str] = set()
    for idx, ev in enumerate(out.event_interpretations):
        ctx = f"event[{idx}:{ev.event_id}]"
        if ev.event_id not in bundle.allowed_event_ids:
            evidence_issues.append(f"{ctx}: unknown event_id '{ev.event_id}' dropped")
            dropped_count += 1
            continue
        if ev.event_id in seen_event_ids:
            normalization_notes.append(f"{ctx}: duplicate event_id '{ev.event_id}' deduplicated")
            dropped_count += 1
            continue
        seen_event_ids.add(ev.event_id)

        ev.evidence_refs = _filter_evidence_refs(
            ev.evidence_refs, bundle, evidence_issues, ctx, normalization_notes=normalization_notes
        )
        if ev.counter_evidence:
            ev.counter_evidence = _filter_evidence_refs(
                ev.counter_evidence,
                bundle,
                evidence_issues,
                f"{ctx}.counter_evidence",
                normalization_notes=normalization_notes,
            )
        if not any(r.type == "event" and r.ref_id == ev.event_id for r in ev.evidence_refs):
            ev.evidence_refs.insert(0, EvidenceRef(type="event", ref_id=ev.event_id, label=ev.title))
        blob = (
            f"{ev.background} {ev.what_happened} {ev.event_actual_changes} "
            f"{ev.coverage_attention_changes} {ev.country_differences} {ev.why_it_matters} "
            f"{' '.join(str(a.get('angle', '')) for a in ev.country_angles)} "
            f"{_research_relevance_blob(ev.research_relevance)}"
        )
        bad_nums = _find_ungrounded_numbers(blob, bundle.allowed_numbers)
        if bad_nums:
            numeric_issues.append(f"{ctx}: ungrounded numbers {bad_nums}")
            ev.needs_review = True
        for code, _, msg in _check_reasoning_text(blob):
            reasoning_issues.append(f"{ctx}[{code}]: {msg}")
            ev.needs_review = True
        if low_global and ev.confidence == "high":
            ev.confidence = "medium"
            downgraded_count += 1
        kept_events.append(ev)
    out.event_interpretations = kept_events

    # 3. Validate topic trends
    for idx, t in enumerate(out.topic_trends):
        ctx = f"topic_trend[{idx}:{t.topic_id}]"
        t.evidence_refs = _filter_evidence_refs(
            t.evidence_refs, bundle, evidence_issues, ctx, normalization_notes=normalization_notes
        )
        if not t.evidence_refs:
            evidence_issues.append(f"{ctx}: missing valid evidence_refs")
            t.needs_review = True
        blob = f"{t.attention_change} {t.stance_change} {t.topic_structure_change} {' '.join(t.drivers)}"
        bad_nums = _find_ungrounded_numbers(blob, bundle.allowed_numbers)
        if bad_nums:
            numeric_issues.append(f"{ctx}: ungrounded numbers {bad_nums}")
            t.needs_review = True
        for code, _, msg in _check_reasoning_text(blob):
            reasoning_issues.append(f"{ctx}[{code}]: {msg}")
            t.needs_review = True
        # Honest history gate: if monthly/weekly history is thin, don't claim "ongoing" without data
        months_n = bundle.historical.get("months_with_data")
        weeks_n = bundle.historical.get("weeks_with_data")
        if t.persistence == "ongoing" and (
            (isinstance(months_n, int) and months_n < 2)
            or (isinstance(weeks_n, int) and weeks_n < 2)
        ):
            t.persistence = "insufficient_history"
            t.limitations.append("历史周期样本不足，已降级为 insufficient_history")
            downgraded_count += 1

    # 4. Validate cross-country items
    for idx, cc in enumerate(out.cross_country):
        ctx = f"cross_country[{idx}]"
        cc.evidence_refs = _filter_evidence_refs(
            cc.evidence_refs, bundle, evidence_issues, ctx, normalization_notes=normalization_notes
        )
        for cf in cc.country_frames:
            cf.evidence_refs = _filter_evidence_refs(
                cf.evidence_refs,
                bundle,
                evidence_issues,
                f"{ctx}.{cf.country_id}",
                normalization_notes=normalization_notes,
            )
        if not cc.evidence_refs and not any(cf.evidence_refs for cf in cc.country_frames):
            evidence_issues.append(f"{ctx}: missing valid evidence_refs")
            cc.needs_review = True
        blob = f"{cc.common_focus} {cc.major_differences} {cc.emerging_or_shifting}"
        bad_nums = _find_ungrounded_numbers(blob, bundle.allowed_numbers)
        if bad_nums:
            numeric_issues.append(f"{ctx}: ungrounded numbers {bad_nums}")
            cc.needs_review = True
        for code, _, msg in _check_reasoning_text(blob):
            reasoning_issues.append(f"{ctx}[{code}]: {msg}")
            cc.needs_review = True

    # 5. Validate stance analyses
    for idx, sa in enumerate(out.stance_analyses):
        ctx = f"stance[{idx}:{sa.scope_id}]"
        sa.evidence_refs = _filter_evidence_refs(
            sa.evidence_refs, bundle, evidence_issues, ctx, normalization_notes=normalization_notes
        )
        if not sa.evidence_refs:
            evidence_issues.append(f"{ctx}: missing valid evidence_refs")
            sa.needs_review = True
        blob = f"{sa.rate_vs_count_note} {sa.coverage_limitation} {' '.join(sa.drivers)}"
        bad_nums = _find_ungrounded_numbers(blob, bundle.allowed_numbers)
        if bad_nums:
            numeric_issues.append(f"{ctx}: ungrounded numbers {bad_nums}")
            sa.needs_review = True
        for code, _, msg in _check_reasoning_text(blob):
            reasoning_issues.append(f"{ctx}[{code}]: {msg}")
            sa.needs_review = True

    # 5b. Validate narrative shifts
    for idx, ns in enumerate(out.narrative_shifts):
        ctx = f"narrative_shift[{idx}]"
        ns.evidence_refs = _filter_evidence_refs(
            ns.evidence_refs, bundle, evidence_issues, ctx, normalization_notes=normalization_notes
        )
        if not ns.evidence_refs:
            evidence_issues.append(f"{ctx}: missing valid evidence_refs")
            ns.needs_review = True
        blob = f"{ns.narrative_theme} {ns.summary}"
        bad_nums = _find_ungrounded_numbers(blob, bundle.allowed_numbers)
        if bad_nums:
            numeric_issues.append(f"{ctx}: ungrounded numbers {bad_nums}")
            ns.needs_review = True
        for code, _, msg in _check_reasoning_text(blob):
            reasoning_issues.append(f"{ctx}[{code}]: {msg}")
            ns.needs_review = True

    # 6. Validate outlook signals (enforce conditional phrasing & reasoning rules)
    for idx, sig in enumerate(out.outlook_signals):
        ctx = f"outlook[{idx}]"
        sig.evidence_refs = _filter_evidence_refs(
            sig.evidence_refs, bundle, evidence_issues, ctx, normalization_notes=normalization_notes
        )
        if not sig.evidence_refs:
            evidence_issues.append(f"{ctx}: missing valid evidence_refs")
            sig.needs_review = True
        blob = (
            f"{sig.signal} {sig.reasoning} {sig.potential_trigger} "
            f"{sig.invalidation_condition} {_research_relevance_blob(sig.research_relevance)}"
        )
        bad_nums = _find_ungrounded_numbers(blob, bundle.allowed_numbers)
        if bad_nums:
            numeric_issues.append(f"{ctx}: ungrounded numbers {bad_nums}")
            sig.needs_review = True
        for code, _, msg in _check_reasoning_text(blob):
            reasoning_issues.append(f"{ctx}[{code}]: {msg}")
            sig.needs_review = True
        if _CERTAINTY_RE.search(blob):
            reasoning_issues.append(f"{ctx}[outlook_non_conditional]: outlook uses absolute certainty language")
            sig.needs_review = True
            sig.uncertainty = (
                (sig.uncertainty + "；" if sig.uncertainty else "")
                + "该项为条件性观察判断，非既定预测"
            )
        elif not any(h in (sig.signal + sig.reasoning + sig.uncertainty) for h in _CONDITIONAL_HINTS):
            sig.uncertainty = (
                (sig.uncertainty + "；" if sig.uncertainty else "")
                + "需视后续事件与媒体跟进情况动态验证"
            )
        if low_global and sig.confidence == "high":
            sig.confidence = "low"
            downgraded_count += 1

    total_issues = len(numeric_issues) + len(evidence_issues) + len(reasoning_issues)
    needs_review = total_issues > 0
    if dropped_count > 0 and not out.findings and not out.event_interpretations and not out.outlook_signals:
        out.status = "degraded"
    elif needs_review:
        out.status = "needs_review"
    elif bundle.global_article_count == 0:
        out.status = "insufficient_data"
    else:
        out.status = "completed"

    validation_summary = {
        "ok": total_issues == 0,
        "status": out.status,
        "needs_review": needs_review,
        "numeric_issues": numeric_issues,
        "evidence_issues": evidence_issues,
        "reasoning_issues": reasoning_issues,
        "normalization_notes": normalization_notes,
        "dropped_count": dropped_count,
        "downgraded_count": downgraded_count,
    }
    out.meta["validation_summary"] = validation_summary
    return out, validation_summary
