"""Unified Assessment Engine (Phase 5): single execution framework for all 9 V2.0 assessment tasks.

Design invariants:
- Reuses existing EvidencePackage builder (evidence.py), 3-layer Validator (validator.py),
  DeepSeek JSON client (deepseek.py), budget guard (budget.py), and ReportNarrativeTask DB cache.
- Never builds 9 separate ad-hoc agents; all 9 task types execute through one unified runner.
- Strictly separates Observations (Fact), Interpretations (Inference), and Hypotheses (Hypothesis).
- Handles zero-data / insufficient_data, LLM timeout, JSON failure, and budget exhaustion cleanly.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from gni.analysis.budget import llm_allowed, snapshot_budget
from gni.analysis.deepseek import DeepSeekLLMProvider, _extract_json
from gni.core.config import Settings, get_settings
from gni.core.contracts import (
    ASSESSMENT_SCHEMA_VERSION,
    AssessmentResultContract,
    EvidencePackageContract,
)
from gni.infrastructure.models import ReportNarrativeTask
from gni.reports.narrative.evidence import (
    EvidenceBundle,
    build_task_evidence_package,
    prepare_evidence_bundle,
)
from gni.reports.narrative.assessment_validator import NarrativeTaskOutput, validate_task_output
from gni.reports.narrative.llm_client import (
    COMMON_HARD_RULES as _COMMON_HARD_RULES,
    FINDING_SCHEMA_HINT as _FINDING_SCHEMA_HINT,
    JsonLLMClient,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AssessmentTaskSpec:
    task_type: str
    title_zh: str
    prompt_version: str
    required_metrics: tuple[str, ...]
    required_evidence_kinds: tuple[str, ...]
    system_prompt: str
    task_instructions: str
    max_tokens: int = 3600
    legacy_alias: str | None = None


_UNIFIED_OUTPUT_HINT = (
    "输出 JSON 必须包含：\n"
    "- summary: string（简明执行摘要，禁止编造数字）\n"
    "- findings: list（采用统一 Research Finding 结构，严格区分 information_type='fact'|'reported_claim'|'observation'|'interpretation'|'hypothesis'|'forecast'，每条 fact/observation 必须附 >=1 条输入真实 evidence_refs，高置信度须附 confidence_basis）\n"
    "- uncertainties: list[string]（样本、覆盖度或归因局限）\n"
    "- follow_up_questions: list[string]（待核查/持续跟踪问题）\n"
    + _FINDING_SCHEMA_HINT
)


def _build_assessment_registry() -> dict[str, AssessmentTaskSpec]:
    specs = [
        AssessmentTaskSpec(
            task_type="overall_situation_assessment",
            title_zh="全局涉华态势综合研判",
            prompt_version="assess_overall_v2.3",
            required_metrics=("GLOBAL", "COUNTRY", "BOARD", "TOPIC"),
            required_evidence_kinds=("metrics", "events", "representative_evidence", "counter_evidence"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务1：Overall Situation Assessment】写作对象是金融与政策研究人员，请使用自然、克制的中文研报语言，并严格遵循文末【周期定位】的视角。\n"
            "硬性写作规范：\n"
            "1) 严禁在 summary、title、conclusion、observation、context、interpretation 正文中出现任何系统内部标识或机器字段（例如 metric:COUNTRY:IN、event 1e75acb9、article_count=、stance_coverage=、pct_change=、UUID 等），统计数字请用自然中文表达，引用证据只放在 evidence_refs 数组里。\n"
            "2) 严禁把“无显著变化”“样本不足不宜判定”“负面占比小幅上升但不构成立场转向”等阴性或免责声明作为 Key Finding，这类数据局限统一写进 uncertainties。\n"
            "3) 与“重点事件研判”分工：单一事件的逐条细节由 event_analysis 负责；本任务提炼 3–4 条彼此独立的核心发现（findings），同一事件最多被一条 finding 引用，严禁多条 finding 围绕同一事件反复展开。",
            task_instructions=(
                "基于 EVIDENCE_PACKAGE，严格按【周期定位】为金融与政策研究人员撰写 3–4 条彼此独立的核心发现（findings，按 importance 排序）：\n"
                "- 日报聚焦当日增量动态、突发放量与高风险异动信号（勿在单日样本上硬拔长期趋势）；\n"
                "- 周报聚焦本周主导舆论的 2–3 条核心主线演化与跨国媒体分歧；\n"
                "- 月报聚焦月度结构性偏移（区分噪音与持续趋势）及宏观/产业/地缘长期含义。\n"
                "不要把纯统计播报或样本量免责声明写成 finding（样本局限统一放 uncertainties）。\n"
                "额外字段：important_changes (list[str]), main_drivers (list[str])。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
            legacy_alias="executive_analysis",
        ),
        AssessmentTaskSpec(
            task_type="change_detection_assessment",
            title_zh="周期变化与异常检测研判",
            prompt_version="assess_change_v2.3",
            required_metrics=("GLOBAL", "COUNTRY", "TOPIC"),
            required_evidence_kinds=("metrics", "historical_comparison", "representative_evidence"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务2：Change Detection】面向金融与政策研究人员提炼当期最值得关注的主线变化与重心偏移，用自然中文研报语言表达。\n"
            "硬性写作规范：\n"
            "1) 严禁在正文中出现 metric:...、event UUID、article_count=、prev=、delta=、stance_coverage= 等机器格式字段，证据与指标引用只放在 evidence_refs。\n"
            "2) 只提炼由真实新闻事件、主线演化或跨国分歧驱动的实质变化；纯属小样本波动、无实质变化或信源噪声的内容不要写成 finding，统一归入 uncertainties。\n"
            "3) 每次变化必须讲清背后的新闻主线、跨国切入差异与研究含义，严禁写成机械的数字涨跌播报。",
            task_instructions=(
                "基于 EVIDENCE_PACKAGE 中的历史基线对比与变化信号，提炼 2–4 条实质变化与主线偏移（findings）：\n"
                "讲清相比上一周期舆论重心往哪偏移、哪些国家媒体视角出现分化、背后的具体驱动事件是什么；小样本不确定性统一归入 uncertainties。\n"
                "额外字段：important_changes (list[str]), main_drivers (list[str])。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
        ),
        AssessmentTaskSpec(
            task_type="event_analysis",
            title_zh="重点事件研究级深度研判",
            prompt_version="assess_event_v2.2",
            required_metrics=("GLOBAL", "COUNTRY"),
            required_evidence_kinds=("events", "representative_evidence", "counter_evidence"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务3：Event Analysis】聚焦新闻事实与跨国视角，禁止把篇幅浪费在重复“大盘报道量放量/样本不足”等统计套话上。若多个候选事件实质属于同一核心事件（如同一选举的投票与开票），合并为一个事件条目分析，禁止重复。每个重点事件必须讲清：1) 发生了什么具体事实与新进展 2) 各报道国家（US/IN/DE/AU/RU等）各自抓了什么角度、怎么评价中国（country_angles 逐国一句话概括） 3) 跨国差异与反证 4) 研究关联与后续观察。严禁混淆 event_time 与 published_at，严禁将潜在关联写成已发生的经济影响。",
            task_instructions=(
                "【必填键】输出 JSON 必须包含 event_interpretations 数组键（有重点事件时不得为空数组或省略）。"
                "针对 EVIDENCE_PACKAGE.events 中的核心事件（最多 4 件，同主题子事件请合并，禁止重复），每个重点事件作为 event_interpretations 的一项输出；"
                "findings 仅保留 2 条事件视角的补充观察，其余细节放入 event_interpretations；每个文本字段保持精炼（单句，不超过 80 字）；"
                "严禁把事件分析只写入 findings、interpretations 或 key_findings 代替 event_interpretations。"
                "每项包含：\n"
                "event_id, title, what_happened（一句话讲清核心事实）, event_actual_changes（最新实质进展）, background（必要背景）, "
                "coverage_attention_changes（媒体报道与来源国覆盖）, country_differences（跨国视角核心差异）, "
                "country_angles (list of {country_id, angle}，按国家逐一概括该国媒体关注焦点与对华切入角度), "
                "media_viewpoints (list[str]), why_it_matters（研究价值说明）, "
                "research_relevance ({domains, relevance_explanation, transmission_channels}), "
                "counter_evidence (list[EvidenceRef]), what_to_monitor (list[str] 后续观察), evidence_refs, confidence, confidence_basis, limitations。\n"
                "key_findings 仅提炼 3-4 条高信息量的事件/视角实质发现，不要重复统计免责声明。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
            max_tokens=8192,
            legacy_alias="event_analysis",
        ),
        AssessmentTaskSpec(
            task_type="topic_analysis",
            title_zh="议题格局与持续性研判",
            prompt_version="assess_topic_v2.2",
            required_metrics=("BOARD", "TOPIC"),
            required_evidence_kinds=("metrics", "representative_evidence", "events"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务4：Topic Analysis】严格沿用 4 大板块 × 15 议题体系，分析核心议题的关注度、变化趋势、持续性与驱动事件，注意多议题重叠统计口径。输出必须精炼，防止冗长。",
            task_instructions=(
                "聚焦当期最活跃或变化最显著的议题（topic_trends 最多输出 5 个核心议题，禁止把 15 个议题全部展开），"
                "findings 仅保留 2–3 条高信息量议题格局判断；每个文本字段保持精炼（单句，不超过 80 字），每项 evidence_refs 最多 2 条。\n"
                "额外字段：topic_trends (list of {topic_id, topic_label, attention_change, stance_change, topic_structure_change, drivers, persistence, evidence_refs, confidence, limitations})。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
            max_tokens=8192,
        ),
        AssessmentTaskSpec(
            task_type="country_comparison",
            title_zh="国别媒体报道对比研判",
            prompt_version="assess_country_v2.1",
            required_metrics=("COUNTRY",),
            required_evidence_kinds=("metrics", "current_articles", "representative_evidence", "counter_evidence"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务5：Country Comparison】按信源所属国家比较报道量、议题结构、立场分布与叙事差异，必须同步披露各国样本量与立场覆盖率限制。",
            task_instructions=(
                "对比主要报道国家的涉华关注重点、立场分布与叙事差异，输出 cross_country 数组：\n"
                "{subject_type, subject_id, subject_label, common_focus, country_frames: [{country_id, main_frame, unique_angle, sample_note, evidence_refs}], major_differences, emerging_or_shifting, insufficient_sample_countries, evidence_refs, confidence}。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
        ),
        AssessmentTaskSpec(
            task_type="narrative_analysis",
            title_zh="叙事结构与演化扩散研判",
            prompt_version="assess_narrative_v2.1",
            required_metrics=("GLOBAL", "COUNTRY", "TOPIC"),
            required_evidence_kinds=("narratives", "representative_evidence", "counter_evidence"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务6：Narrative Analysis】识别主导叙事、新兴叙事、衰退叙事、叙事分化与跨国扩散；严禁仅凭多国叙事相似推断协调传播。",
            task_instructions=(
                "基于 EVIDENCE_PACKAGE.narratives 与正反例证据，分析主导叙事、新兴/分化叙事与反证声音。\n"
                "额外字段：narrative_shifts (list of {narrative_theme, direction, countries, summary, evidence_refs, confidence, limitations})。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
        ),
        AssessmentTaskSpec(
            task_type="sentiment_stance_analysis",
            title_zh="情感与对华立场独立研判",
            prompt_version="assess_sentiment_stance_v2.1",
            required_metrics=("GLOBAL", "COUNTRY"),
            required_evidence_kinds=("metrics", "current_articles", "representative_evidence", "counter_evidence"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务7：Sentiment & Stance Analysis】严格区分情感（Sentiment）与对华立场（Stance, target='china_mainland'）；必须区分媒体自身观点（media）与引述对象观点（quoted_actor），Unclassified 不进入正中负分母。",
            task_instructions=(
                "分别评估媒体样本的情感基调与对中国大陆的媒体自身立场分布，明确指出 Unclassified 比例、立场覆盖率与引述观点占比。\n"
                "额外字段：stance_analyses (list of {scope_type, scope_id, scope_label, rate_vs_count_note, drivers, coverage_limitation, evidence_refs, confidence})。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
        ),
        AssessmentTaskSpec(
            task_type="risk_signal_assessment",
            title_zh="风险信号与关注度分离研判",
            prompt_version="assess_risk_signal_v2.1",
            required_metrics=("GLOBAL", "COUNTRY", "TOPIC"),
            required_evidence_kinds=("historical_comparison", "events", "narratives", "representative_evidence"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务8：Risk & Signal Assessment】必须严格区分三者：1) 报道量变化 2) 媒体表达变化 3) 现实世界风险。禁止将负面报道数量增加直接等同于实际风险上升或趋势反转。",
            task_instructions=(
                "评估当日潜在异动与风险信号，并逐条标注信号状态（signal_state: new|intensifying|persistent|weakening|reversal|unconfirmed）及替代解释（alternative_explanation）。\n"
                "额外字段：outlook_signals (list of {signal, observation_object, signal_state, time_certainty, expected_time, evidence_refs, trigger_metrics, reasoning, confidence, what_to_monitor, potential_trigger, invalidation_condition, alternative_explanation, research_relevance, uncertainty})。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
        ),
        AssessmentTaskSpec(
            task_type="outlook_assessment",
            title_zh="条件性展望与观察清单",
            prompt_version="assess_outlook_v2.1",
            required_metrics=("GLOBAL", "TOPIC"),
            required_evidence_kinds=("events", "narratives", "historical_comparison", "representative_evidence"),
            system_prompt=_COMMON_HARD_RULES
            + "\n\n【任务9：Outlook】必须采用条件性展望，逐项给出 Observation Object、Current Evidence、Possible Development、Trigger Condition、Invalidation Condition、Alternative Scenario 与 Uncertainty，并严格标注时间确定性（confirmed_date | expected_window | undated），严禁把模型推测时间写成确定日期。",
            task_instructions=(
                "输出条件性展望与后续监测清单（outlook_signals），每项必须包含：\n"
                "signal（可能演变）, observation_object（观察对象）, signal_state (new|intensifying|persistent|weakening|reversal|unconfirmed), "
                "time_certainty (confirmed_date|expected_window|undated), expected_time（已知日期或预期窗口，无则留空）, "
                "evidence_refs（当前证据）, reasoning（推演依据）, potential_trigger（验证/触发条件）, invalidation_condition（推翻/失效条件）, "
                "alternative_scenario（替代情景）, research_relevance ({domains, relevance_explanation, transmission_channels}), "
                "uncertainty（不确定性）, what_to_monitor (list[str]), confidence。\n"
                + _UNIFIED_OUTPUT_HINT
            ),
            legacy_alias="emerging_signals",
        ),
    ]
    return {s.task_type: s for s in specs}


ASSESSMENT_TASK_SPECS: dict[str, AssessmentTaskSpec] = _build_assessment_registry()

CANONICAL_ASSESSMENT_TASKS: tuple[str, ...] = tuple(ASSESSMENT_TASK_SPECS.keys())

_ALIAS_TO_CANONICAL: dict[str, str] = {
    "executive_analysis": "overall_situation_assessment",
    "emerging_signals": "outlook_assessment",
}


def resolve_task_type(task_type: str) -> str:
    return _ALIAS_TO_CANONICAL.get(task_type, task_type)


def list_assessment_tasks() -> list[AssessmentTaskSpec]:
    return list(ASSESSMENT_TASK_SPECS.values())


def get_assessment_task_spec(task_type: str) -> AssessmentTaskSpec:
    canonical = resolve_task_type(task_type)
    if canonical not in ASSESSMENT_TASK_SPECS:
        raise ValueError(f"Unknown assessment task_type: {task_type}")
    return ASSESSMENT_TASK_SPECS[canonical]


def _build_assessment_user_prompt(
    spec: AssessmentTaskSpec,
    pkg: EvidencePackageContract,
) -> str:
    compact = pkg.model_dump(mode="json")
    raw_json = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    if len(raw_json) > 15000:
        compact["current_articles"] = compact["current_articles"][:8]
        compact["representative_evidence"] = compact["representative_evidence"][:8]
        compact["counter_evidence"] = compact["counter_evidence"][:4]
        raw_json = json.dumps(compact, ensure_ascii=False, separators=(",", ":"))
    return (
        f"TASK_TYPE: {spec.task_type} ({spec.title_zh})\n"
        f"PROMPT_VERSION: {spec.prompt_version}\n"
        f"EVIDENCE_PACKAGE_ID: {pkg.package_id}\n\n"
        f"{spec.task_instructions}\n\n"
        f"=== EVIDENCE_PACKAGE (ONLY ALLOWED FACTS, METRICS & REF_IDS) ===\n"
        f"{raw_json}\n"
    )


def _overall_confidence(output: NarrativeTaskOutput, coverage: dict[str, Any]) -> str:
    if coverage.get("is_insufficient_data") or int(coverage.get("global_article_count") or 0) < 3:
        return "low"
    confs = [f.confidence for f in output.findings]
    if not confs:
        return "low"
    if all(c == "high" for c in confs) and not coverage.get("low_sample_scopes"):
        return "high"
    if any(c in {"high", "medium"} for c in confs):
        return "medium"
    return "low"


_REPORT_CONTEXT_PREFIX: dict[str, str] = {
    "daily": "【周期定位：每日情报 Daily】聚焦当日增量动态、突发放量与高风险异动信号，以及次日观察要点；简洁克制，严禁在单日薄样本上强行拔高为长期结构性趋势。",
    "weekly": "【周期定位：每周分析 Weekly】聚焦本周主导涉华舆论的 2–3 条核心主线演化、跨国媒体切入分歧以及相比上周的重心偏移；绝不写成机械的数字涨跌播报，也不简单拼接日报。",
    "monthly": "【周期定位：每月研判 Monthly】聚焦月度结构性偏移与长期判断，区分短期事件噪音与持续性趋势，提炼议题格局、国别媒体画像、叙事演变及对宏观/产业/地缘研究的长期含义。",
}


def effective_prompt_version(spec: AssessmentTaskSpec, report_type: str) -> str:
    """Return report-scoped prompt_version (preserves legacy daily v2.0 key for backward compatibility)."""
    rt = (report_type or "daily").strip().lower()
    if rt == "daily":
        return spec.prompt_version
    return f"{rt}:{spec.prompt_version}"


def to_unified_assessment_result(
    *,
    task_type: str,
    validated: NarrativeTaskOutput,
    evidence_package: EvidencePackageContract,
    validation_result: dict[str, Any],
    status: str,
    model_version: str,
    prompt_version: str,
    report_type: str | None = None,
    period: str | None = None,
    evidence_hash: str | None = None,
) -> AssessmentResultContract:
    """Project validated NarrativeTaskOutput into canonical AssessmentResultContract."""
    observations: list[dict[str, Any]] = []
    interpretations: list[dict[str, Any]] = []
    hypotheses: list[dict[str, Any]] = []
    key_findings: list[dict[str, Any]] = []
    all_ev_refs: list[dict[str, Any]] = []
    supporting_metrics: list[str] = []
    counter_ev: list[dict[str, Any]] = []

    seen_ref_keys: set[tuple[str, str]] = set()
    forecast_findings_as_watch: list[dict[str, Any]] = []
    for f in validated.findings:
        fd = f.model_dump()
        key_findings.append(fd)
        if f.information_type in {"fact", "observation"} or f.classification == "Fact":
            observations.append(fd)
        elif f.information_type == "hypothesis" or f.classification == "Hypothesis":
            hypotheses.append(fd)
        elif f.information_type == "forecast" or f.classification == "Outlook":
            forecast_findings_as_watch.append(fd)
        else:
            interpretations.append(fd)
        for m in f.supporting_metrics:
            if m not in supporting_metrics:
                supporting_metrics.append(m)
        for ref in f.evidence_refs:
            rd = ref.model_dump()
            k = (rd["type"], rd["ref_id"])
            if k not in seen_ref_keys:
                seen_ref_keys.add(k)
                all_ev_refs.append(rd)
        for cref in f.counter_evidence:
            counter_ev.append(cref.model_dump())

    # Include event/country/signal-level evidence_refs & watch_items
    watch_items: list[dict[str, Any]] = []
    seen_watch_signals: set[str] = set()
    for sig in validated.outlook_signals:
        sd = sig.model_dump()
        watch_items.append(sd)
        if sig.signal:
            seen_watch_signals.add(sig.signal.strip().lower())
        for ref in sig.evidence_refs:
            rd = ref.model_dump()
            k = (rd["type"], rd["ref_id"])
            if k not in seen_ref_keys:
                seen_ref_keys.add(k)
                all_ev_refs.append(rd)
    for ff in forecast_findings_as_watch:
        sig_txt = str(ff.get("conclusion") or ff.get("title") or "").strip()
        if sig_txt and sig_txt.lower() not in seen_watch_signals:
            seen_watch_signals.add(sig_txt.lower())
            watch_items.append(
                {
                    "signal": sig_txt,
                    "observation_object": str(ff.get("title") or ""),
                    "reasoning": str(ff.get("reasoning") or ""),
                    "evidence_refs": ff.get("evidence_refs") or [],
                    "confidence": ff.get("confidence") or "medium",
                    "research_relevance": ff.get("research_relevance"),
                    "kind": "forecast_finding",
                }
            )
    for q in validated.follow_up_questions:
        watch_items.append({"signal": q, "kind": "follow_up_question"})

    # Attach package-level counter_evidence if model did not explicitly cite them
    if not counter_ev and evidence_package.counter_evidence:
        counter_ev = [
            {
                "type": "article",
                "ref_id": c.get("article_id", ""),
                "evidence_id": c.get("evidence_id"),
                "label": str(c.get("text_span") or "")[:140],
            }
            for c in evidence_package.counter_evidence[:3]
            if c.get("article_id")
        ]

    if not supporting_metrics:
        for m in evidence_package.metrics[:5]:
            if m.get("metric_ref_id"):
                supporting_metrics.append(str(m["metric_ref_id"]))

    limitations = list(dict.fromkeys(list(evidence_package.limitations) + list(validated.uncertainties)))
    details: dict[str, Any] = {}
    _detail_mappings = (
        ("event_interpretations", "event_interpretations"),
        ("topic_trends", "topic_deep_dives"),
        ("cross_country", "cross_country_comparisons"),
        ("stance_analyses", "stance_observations"),
        ("narrative_shifts", "narrative_shifts"),
        ("outlook_signals", "outlook_signals"),
    )
    for attr_name, detail_key in _detail_mappings:
        val = getattr(validated, attr_name, None)
        if val:
            details[detail_key] = [
                x.model_dump() if hasattr(x, "model_dump") else x for x in val
            ]
    if getattr(validated, "important_changes", None):
        details["important_changes"] = list(validated.important_changes)
    if getattr(validated, "main_drivers", None):
        details["main_drivers"] = list(validated.main_drivers)

    valid_status = status if status in {"completed", "needs_review", "insufficient_data", "degraded", "failed"} else "needs_review"
    now_iso = datetime.now(timezone.utc).isoformat()
    return AssessmentResultContract(
        task_type=task_type,
        task_version=prompt_version,
        report_type=report_type,
        period=period,
        evidence_hash=evidence_hash,
        executive_summary=validated.summary,
        key_findings=key_findings,
        observations=observations,
        interpretations=interpretations,
        hypotheses=hypotheses,
        evidence_refs=all_ev_refs,
        supporting_metrics=supporting_metrics,
        counter_evidence=counter_ev,
        confidence=_overall_confidence(validated, evidence_package.coverage),  # type: ignore[arg-type]
        limitations=limitations,
        watch_items=watch_items,
        details=details,
        status=valid_status,  # type: ignore[arg-type]
        validation_result=validation_result,
        generated_at=now_iso,
        model_version=model_version,
        prompt_version=prompt_version,
        schema_version=ASSESSMENT_SCHEMA_VERSION,
        metadata={
            "schema_version": ASSESSMENT_SCHEMA_VERSION,
            "evidence_package_id": evidence_package.package_id,
            "prompt_version": prompt_version,
            "model_version": model_version,
            "generated_at": now_iso,
            "report_type": report_type,
            "period": period,
            "evidence_hash": evidence_hash,
        },
    )


def _insufficient_data_result(
    spec: AssessmentTaskSpec,
    pkg: EvidencePackageContract,
) -> AssessmentResultContract:
    return AssessmentResultContract(
        task_type=spec.task_type,
        executive_summary="当前统计窗口内无足够涉华监测证据，暂不生成推测性研判结论。",
        key_findings=[],
        observations=[],
        interpretations=[],
        hypotheses=[],
        evidence_refs=[],
        supporting_metrics=[str(m["metric_ref_id"]) for m in pkg.metrics[:3] if m.get("metric_ref_id")],
        counter_evidence=[],
        confidence="low",
        limitations=list(pkg.limitations) or ["当前窗口无涉华报道，证据不足。"],
        watch_items=[],
        status="insufficient_data",
        validation_result={"passed": True, "errors": [], "warnings": ["insufficient_data_short_circuit"]},
        metadata={
            "schema_version": ASSESSMENT_SCHEMA_VERSION,
            "evidence_package_id": pkg.package_id,
            "prompt_version": spec.prompt_version,
            "model_version": "deterministic_gate",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
    )


def _deterministic_degraded_result(
    spec: AssessmentTaskSpec,
    pkg: EvidencePackageContract,
    *,
    reason: str,
) -> AssessmentResultContract:
    """Grounded deterministic fallback when LLM is unavailable/times out (no fabricated prose)."""
    g = next((m for m in pkg.metrics if m.get("metric_ref_id") == "metric:GLOBAL:ALL"), None)
    obs: list[dict[str, Any]] = []
    ev_refs: list[dict[str, Any]] = []
    metrics_refs: list[str] = []
    if g:
        mref = str(g["metric_ref_id"])
        metrics_refs.append(mref)
        ev_refs.append({"type": "metric", "ref_id": mref, "label": "全球涉华统计快照"})
        cov_rate = g.get("stance_coverage_rate")
        if cov_rate is None and g.get("stance_coverage_pct") is not None:
            cov_rate = float(g["stance_coverage_pct"]) / 100.0
        obs.append(
            {
                "title": "确定性统计快照摘要",
                "conclusion": (
                    f"当期涉华去重文章 {g.get('article_count', 0)} 篇，"
                    f"立场覆盖率 {float(cov_rate or 0.0):.0%}。"
                ),
                "classification": "Fact",
                "information_type": "observation",
                "evidence_refs": [{"type": "metric", "ref_id": mref, "label": "全球涉华统计快照"}],
                "supporting_metrics": [mref],
                "confidence": "low",
                "limitations": [f"LLM 研判不可用已降级：{reason}"],
            }
        )
    for rep in pkg.representative_evidence[:3]:
        if rep.get("article_id"):
            ev_refs.append(
                {
                    "type": "article",
                    "ref_id": rep["article_id"],
                    "evidence_id": rep.get("evidence_id"),
                    "label": str(rep.get("text_span") or "")[:120],
                }
            )
    return AssessmentResultContract(
        task_type=spec.task_type,
        executive_summary=f"LLM 研判暂不可用（{reason}），已保留确定性统计与原文证据引用。",
        key_findings=obs,
        observations=obs,
        interpretations=[],
        hypotheses=[],
        evidence_refs=ev_refs,
        supporting_metrics=metrics_refs,
        counter_evidence=[
            {
                "type": "article",
                "ref_id": c["article_id"],
                "evidence_id": c.get("evidence_id"),
                "label": str(c.get("text_span") or "")[:120],
            }
            for c in pkg.counter_evidence[:3]
            if c.get("article_id")
        ],
        confidence="low",
        limitations=list(dict.fromkeys(list(pkg.limitations) + [f"降级原因：{reason}"])),
        watch_items=[],
        status="degraded",
        validation_result={"passed": True, "errors": [], "warnings": [f"degraded:{reason}"]},
        metadata={
            "schema_version": ASSESSMENT_SCHEMA_VERSION,
            "evidence_package_id": pkg.package_id,
            "prompt_version": spec.prompt_version,
            "model_version": "deterministic_fallback",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
    )


def _persist_assessment_task(
    session: Session,
    *,
    report_type: str,
    period: str,
    spec: AssessmentTaskSpec,
    evidence_hash: str,
    result: AssessmentResultContract,
    raw_output: str | None = None,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    latency_ms: int = 0,
    cost_usd: float = 0.0,
    error_message: str | None = None,
) -> ReportNarrativeTask:
    pv = effective_prompt_version(spec, report_type)
    existing = session.scalar(
        select(ReportNarrativeTask).where(
            ReportNarrativeTask.report_type == report_type,
            ReportNarrativeTask.period == period,
            ReportNarrativeTask.task_type == spec.task_type,
            ReportNarrativeTask.prompt_version == pv,
        )
    )
    now = datetime.now(timezone.utc)

    def _apply_fields(row: ReportNarrativeTask) -> None:
        row.evidence_hash = evidence_hash
        row.model_version = str(result.metadata.get("model_version") or "")
        row.status = result.status
        row.raw_output = raw_output
        row.validated_output = result.model_dump(mode="json")
        row.validation_result = result.validation_result
        row.prompt_tokens = prompt_tokens
        row.completion_tokens = completion_tokens
        row.total_tokens = total_tokens
        row.latency_ms = latency_ms
        row.estimated_cost_usd = cost_usd
        row.error_message = error_message
        row.updated_at = now

    if existing is None:
        candidate = ReportNarrativeTask(
            id=str(uuid4()),
            report_type=report_type,
            period=period,
            task_type=spec.task_type,
            prompt_version=pv,
            created_at=now,
        )
        _apply_fields(candidate)
        try:
            with session.begin_nested():
                session.add(candidate)
                session.flush()
            return candidate
        except IntegrityError:
            existing = session.scalar(
                select(ReportNarrativeTask).where(
                    ReportNarrativeTask.report_type == report_type,
                    ReportNarrativeTask.period == period,
                    ReportNarrativeTask.task_type == spec.task_type,
                    ReportNarrativeTask.prompt_version == pv,
                )
            )
            if existing is None:
                raise

    _apply_fields(existing)
    session.flush()
    return existing


_EVENT_SCHEMA_RETRY_HINT = (
    "\n\n【格式纠正】上一次输出缺少 event_interpretations 数组，这是必填键。"
    "请重新输出完整 JSON：对 EVIDENCE_PACKAGE.events 中每个重点事件，在 event_interpretations 中填入一项"
    "（含 event_id、title、what_happened、country_angles），与 findings 并列输出，不得省略。"
)


def run_assessment_task(
    session: Session,
    *,
    task_type: str,
    report_type: str,
    payload: dict[str, Any],
    bundle: EvidenceBundle | None = None,
    client: JsonLLMClient | None = None,
    settings: Settings | None = None,
    force: bool = False,
    allow_fallback: bool = True,
) -> AssessmentResultContract:
    """Unified execution entrypoint for any of the 9 V2.0 assessment tasks."""
    spec = get_assessment_task_spec(task_type)
    period = str(payload.get("period") or "")
    pkg, ev_bundle = build_task_evidence_package(
        session,
        task_type=spec.task_type,
        report_type=report_type,
        payload=payload,
        bundle=bundle,
    )

    pv = effective_prompt_version(spec, report_type)
    cfg = settings or get_settings()
    target_model = cfg.llm_model
    # 1. Strict cache lookup in ReportNarrativeTask (version-aware)
    cache_invalidation_reason: str | None = None
    if not force:
        cached = session.scalar(
            select(ReportNarrativeTask).where(
                ReportNarrativeTask.report_type == report_type,
                ReportNarrativeTask.period == period,
                ReportNarrativeTask.task_type == spec.task_type,
                ReportNarrativeTask.prompt_version == pv,
                ReportNarrativeTask.evidence_hash == ev_bundle.evidence_hash,
                ReportNarrativeTask.status.in_(["completed", "needs_review", "insufficient_data"]),
            )
        )
        if cached and isinstance(cached.validated_output, dict):
            val_out = cached.validated_output
            cached_meta = val_out.get("metadata") or {}
            cached_req_model = str(
                cached_meta.get("requested_model")
                or cached.model_version
                or val_out.get("model_version")
                or ""
            ).strip()
            cached_schema = str(val_out.get("schema_version") or ASSESSMENT_SCHEMA_VERSION)
            cached_meth = str(val_out.get("methodology_version") or "methodology_v1.0")
            cached_tax = str(val_out.get("taxonomy_version") or "taxonomy_v1.0")
            cache_valid = True
            if cached_req_model and target_model and cached_req_model != target_model:
                cache_invalidation_reason = f"model_version_changed:{cached_req_model}->{target_model}"
                cache_valid = False
            elif cached_schema != ASSESSMENT_SCHEMA_VERSION:
                cache_invalidation_reason = f"schema_version_changed:{cached_schema}->{ASSESSMENT_SCHEMA_VERSION}"
                cache_valid = False
            elif cached_meth != "methodology_v1.0" or cached_tax != "taxonomy_v1.0":
                cache_invalidation_reason = "methodology_or_taxonomy_changed"
                cache_valid = False
            if cache_valid:
                try:
                    hit = AssessmentResultContract.model_validate(val_out)
                    hit.metadata["cache_hit"] = True
                    return hit
                except Exception:
                    cache_invalidation_reason = "cached_schema_corrupt"
    else:
        cache_invalidation_reason = "force_refresh"

    # 2. Insufficient data short-circuit (zero articles -> never hallucinate)
    if pkg.coverage.get("is_insufficient_data"):
        res = _insufficient_data_result(spec, pkg)
        _persist_assessment_task(
            session,
            report_type=report_type,
            period=period,
            spec=spec,
            evidence_hash=ev_bundle.evidence_hash,
            result=res,
        )
        return res

    # 3. Resolve LLM client & budget gate
    cfg = settings or get_settings()
    llm_client = client
    if llm_client is None:
        if not cfg.llm_api_key:
            if allow_fallback:
                res = _deterministic_degraded_result(spec, pkg, reason="no_llm_api_key")
                _persist_assessment_task(
                    session,
                    report_type=report_type,
                    period=period,
                    spec=spec,
                    evidence_hash=ev_bundle.evidence_hash,
                    result=res,
                    error_message="GNI_LLM_API_KEY not configured",
                )
                return res
            raise RuntimeError("GNI_LLM_API_KEY not configured")
        budget = snapshot_budget(session, cfg)
        if not llm_allowed(budget, estimated_cost_usd=0.01, ignore_article_limit=True):
            res = _deterministic_degraded_result(spec, pkg, reason="daily_budget_exhausted")
            _persist_assessment_task(
                session,
                report_type=report_type,
                period=period,
                spec=spec,
                evidence_hash=ev_bundle.evidence_hash,
                result=res,
                error_message="Daily LLM budget exhausted",
            )
            return res
        llm_client = DeepSeekLLMProvider(cfg)

    # 4. Call LLM + Schema Validation + 3-Layer Fact/Evidence/Reasoning Validator
    user_prompt = _build_assessment_user_prompt(spec, pkg)
    ctx_prefix = _REPORT_CONTEXT_PREFIX.get((report_type or "daily").strip().lower(), "")
    sys_prompt = f"{spec.system_prompt}\n\n{ctx_prefix}".strip() if ctx_prefix else spec.system_prompt
    try:
        # event_analysis 必须产出 event_interpretations；若模型把事件写进了通用字段，则带纠正提示重试一次。
        max_attempts = 2 if spec.task_type == "event_analysis" else 1
        prompt_for_call = user_prompt
        for attempt in range(max_attempts):
            call = llm_client.generate_json(
                system_prompt=sys_prompt,
                user_prompt=prompt_for_call,
                model=cfg.llm_model,
                temperature=0.2,
                max_tokens=spec.max_tokens,
                timeout=75.0,
                max_retries=2,
            )
            raw_text = call.raw_text or ""
            parsed = dict(call.parsed) if isinstance(call.parsed, dict) and call.parsed else _extract_json(raw_text)
            if not isinstance(parsed, dict):
                raise ValueError("LLM response was not valid JSON")
            parsed.setdefault("task_type", spec.task_type)
            model_out = NarrativeTaskOutput.model_validate(parsed)
            validated, val_report = validate_task_output(model_out, ev_bundle)
            # 只在模型根本没有输出 event_interpretations 时重试；校验器丢弃的条目不属于格式缺失。
            if spec.task_type != "event_analysis" or model_out.event_interpretations or attempt == max_attempts - 1:
                break
            logger.warning("event_analysis returned no event_interpretations; retrying once with schema reminder")
            prompt_for_call = user_prompt + _EVENT_SCHEMA_RETRY_HINT
        status = str(val_report.get("status") or ("needs_review" if val_report.get("needs_review") else "completed"))
        res = to_unified_assessment_result(
            task_type=spec.task_type,
            validated=validated,
            evidence_package=pkg,
            validation_result=val_report,
            status=status,
            model_version=call.model_version or cfg.llm_model,
            prompt_version=pv,
            report_type=report_type,
            period=period,
            evidence_hash=ev_bundle.evidence_hash,
        )
        res.metadata["requested_model"] = target_model
        res.metadata["cache_hit"] = False
        if cache_invalidation_reason:
            res.metadata["cache_invalidation_reason"] = cache_invalidation_reason
        _persist_assessment_task(
            session,
            report_type=report_type,
            period=period,
            spec=spec,
            evidence_hash=ev_bundle.evidence_hash,
            result=res,
            raw_output=raw_text[:20000],
            prompt_tokens=call.prompt_tokens,
            completion_tokens=call.completion_tokens,
            total_tokens=call.total_tokens,
            latency_ms=call.latency_ms,
            cost_usd=call.estimated_cost_usd,
        )
        return res
    except Exception as exc:  # noqa: BLE001
        logger.warning("Assessment task %s failed: %s", spec.task_type, exc)
        if allow_fallback:
            res = _deterministic_degraded_result(spec, pkg, reason=str(exc)[:180])
            res.status = "failed"
            _persist_assessment_task(
                session,
                report_type=report_type,
                period=period,
                spec=spec,
                evidence_hash=ev_bundle.evidence_hash,
                result=res,
                error_message=str(exc)[:500],
            )
            return res
        raise


def run_assessment_suite(
    session: Session,
    *,
    task_types: list[str] | tuple[str, ...] | None = None,
    report_type: str = "daily",
    payload: dict[str, Any],
    client: JsonLLMClient | None = None,
    settings: Settings | None = None,
    force: bool = False,
    allow_fallback: bool = True,
) -> dict[str, AssessmentResultContract]:
    """Run a batch of assessment tasks sharing one DB-backed EvidenceBundle."""
    tasks = list(task_types) if task_types is not None else list(CANONICAL_ASSESSMENT_TASKS)
    shared_bundle = prepare_evidence_bundle(session, report_type=report_type, payload=payload)
    out: dict[str, AssessmentResultContract] = {}
    for tt in tasks:
        canonical = resolve_task_type(tt)
        out[canonical] = run_assessment_task(
            session,
            task_type=canonical,
            report_type=report_type,
            payload=payload,
            bundle=shared_bundle,
            client=client,
            settings=settings,
            force=force,
            allow_fallback=allow_fallback,
        )
    return out
