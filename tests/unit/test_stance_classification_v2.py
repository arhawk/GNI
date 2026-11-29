"""Unit tests for 5-step Stance Classification V2 optimization & unclassified_reason traceability."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from types import SimpleNamespace

from gni.analysis.deepseek import PROMPT_VERSION, DeepSeekLLMProvider, analyze_with_fallback
from gni.analysis.heuristic import _china_stance_v1
from gni.analysis.l3_spans import ChinaSpan
from gni.analysis.relevance import RelevanceAssessment
from gni.analysis.service import validate_and_enrich_article_intelligence
from gni.analysis.stance_util import (
    VALID_UNCLASSIFIED_REASONS,
    extract_v1_china_stance,
    extract_v1_unclassified_reason,
)
from gni.core.config import Settings
from gni.core.contracts import UNCLASSIFIED_REASONS, VOICE_SOURCE_TYPES, ArticleStanceContract
from gni.metrics.v1_stats import V1ArticleInput, compute_v1_stat_snapshots


def _span(text: str) -> ChinaSpan:
    return ChinaSpan(
        paragraph_index=0,
        char_start=0,
        char_end=len(text),
        text_original=text,
        language="en",
        span_type="paragraph",
        related_entities=["China"],
        candidate_targets=["china_mainland"],
        relevance_reason="test",
        extraction_confidence=0.9,
        validation_status="valid",
    )


def _relevance(level: str = "core") -> RelevanceAssessment:
    return RelevanceAssessment(
        relevance_level=level,
        relevance_weight=1.0 if level == "core" else 0.5,
        content_share_estimate=0.5,
        paragraph_hit_share=0.5,
        estimated_china_span_share=0.5,
        headline_prominence=0.8,
        thesis_contribution=0.8,
        china_actor_role="primary",
        analysis_depth="medium",
        reasoning_summary="test",
        assessment_version="rel_v1.0",
        features={},
    )


def _dummy_article(quality_status: str = "processed") -> SimpleNamespace:
    return SimpleNamespace(
        id="art-test-1",
        title="Test China article",
        language="en",
        quality_status=quality_status,
    )


def test_contract_unclassified_reasons_and_voice_sources() -> None:
    assert set(UNCLASSIFIED_REASONS) == VALID_UNCLASSIFIED_REASONS
    assert len(VOICE_SOURCE_TYPES) == 6

    c = ArticleStanceContract(
        stance_label="Unclassified",
        expression_owner="quoted",
        voice_sources=["media", "government", "company", "media_voice", "unknown_ignored"],
        unclassified_reason="quote-only",
        confidence=0.4,
    )
    assert c.expression_owner == "quoted_actor"
    assert c.voice_sources == ["media_voice", "government_official", "company"]
    assert c.unclassified_reason == "QUOTE_ONLY"

    c_invalid = ArticleStanceContract(
        stance_label="Unclassified",
        unclassified_reason="NOT_A_REAL_CODE",
    )
    assert c_invalid.unclassified_reason is None


def test_deepseek_5step_prompt_and_parsing(monkeypatch) -> None:
    captured_prompts: list[str] = []

    def _make_provider(payload: dict) -> DeepSeekLLMProvider:
        settings = Settings(llm_api_key="test-key", llm_model="deepseek-chat")
        prov = DeepSeekLLMProvider(settings)

        def fake_generate(prompt: str, max_tokens: int = 1000) -> str:
            captured_prompts.append(prompt)
            return json.dumps(payload)

        monkeypatch.setattr(prov, "generate", fake_generate)
        return prov

    # 1. Objective factual reporting -> Neutral (media), unclassified_reason=None
    prov1 = _make_provider(
        {
            "topics_v1": ["econ_trade"],
            "china_stance": {
                "target": "china_mainland",
                "stance_label": "Neutral",
                "expression_owner": "media",
                "voice_sources": ["media_voice", "government_official"],
                "unclassified_reason": None,
                "stance_confidence": 0.72,
                "stance_evidence": [{"quote": "The Trump administration announced plans for a new round of tariffs on China."}],
                "reasoning": "Objective factual tariff report without evaluative framing.",
            },
            "sentiment": {"label": "neutral", "confidence": 0.7},
            "narratives": [],
            "entities": [],
            "event_candidates": [],
        }
    )
    out1 = prov1.analyze(
        {"title": "Tariffs", "language": "en", "relevance": {"level": "core"}, "spans_text": "The Trump administration announced plans for a new round of tariffs on China."},
        schema={},
        prompt_version=PROMPT_VERSION,
    )
    assert "Step 1 (Target Identification)" in captured_prompts[0]
    assert "Step 2 (Voice Attribution)" in captured_prompts[0]
    assert "Step 5 (Confidence & Validation)" in captured_prompts[0]
    assert "TARGET_UNCLEAR" in captured_prompts[0]
    assert "MODEL_OUTPUT_INVALID" in captured_prompts[0]
    assert out1["china_stance"]["stance_label"] == "Neutral"
    assert out1["china_stance"]["expression_owner"] == "media"
    assert out1["china_stance"]["unclassified_reason"] is None
    assert out1["china_stance"]["voice_sources"] == ["media_voice", "government_official"]
    assert extract_v1_china_stance(out1) == "Neutral"
    assert extract_v1_unclassified_reason(out1) is None

    # 2. Pure quoted_actor opinion -> forced Unclassified + QUOTE_ONLY even if model guessed Negative
    prov2 = _make_provider(
        {
            "topics_v1": ["diplomacy_bilateral"],
            "china_stance": {
                "target": "china_mainland",
                "stance_label": "Negative",
                "expression_owner": "quoted_actor",
                "voice_sources": ["government_official"],
                "stance_confidence": 0.65,
                "stance_evidence": [{"quote": "Minister warned China poses a challenge."}],
                "reasoning": "Only a quoted official statement.",
            },
        }
    )
    out2 = prov2.analyze(
        {"title": "Minister warns", "language": "en", "relevance": {"level": "core"}, "spans_text": "Minister warned China poses a challenge."},
        schema={},
        prompt_version=PROMPT_VERSION,
    )
    assert out2["china_stance"]["stance_label"] == "Unclassified"
    assert out2["china_stance"]["unclassified_reason"] == "QUOTE_ONLY"
    assert extract_v1_china_stance(out2) == "Unclassified"
    assert extract_v1_unclassified_reason(out2) == "QUOTE_ONLY"

    # 3. Invalid stance_label -> Unclassified + MODEL_OUTPUT_INVALID
    prov3 = _make_provider(
        {
            "topics_v1": [],
            "china_stance": {
                "target": "china_mainland",
                "stance_label": "SomewhatCritical",
                "expression_owner": "media",
                "stance_confidence": 0.5,
            },
        }
    )
    out3 = prov3.analyze(
        {"title": "X", "language": "en", "relevance": {"level": "core"}, "spans_text": "China text."},
        schema={},
        prompt_version=PROMPT_VERSION,
    )
    assert out3["china_stance"]["stance_label"] == "Unclassified"
    assert out3["china_stance"]["unclassified_reason"] == "MODEL_OUTPUT_INVALID"
    assert extract_v1_unclassified_reason(out3) == "MODEL_OUTPUT_INVALID"


def test_analyze_with_fallback_marks_model_output_invalid_on_bad_json(monkeypatch) -> None:
    def bad_generate(self, prompt: str, max_tokens: int = 1000) -> str:
        return "not valid json at all"

    monkeypatch.setattr(DeepSeekLLMProvider, "generate", bad_generate)
    text = "China and the EU held trade consultations in Brussels on Thursday with no major breakthrough reported."
    structured, used_provider, _model, _tokens, _cost = analyze_with_fallback(
        provider_name="deepseek",
        language="en",
        title="China EU talks",
        content_clean=text,
        l2_matched_entities=[{"entity": "China"}],
        spans=[_span(text)],
        relevance=_relevance("core"),
        settings=Settings(llm_api_key="test-key", llm_model="deepseek-chat"),
    )
    assert used_provider == "deepseek_fallback"
    assert extract_v1_china_stance(structured) == "Unclassified"
    assert extract_v1_unclassified_reason(structured) == "MODEL_OUTPUT_INVALID"


def test_heuristic_reasons_and_short_body_guard() -> None:
    # Target unclear
    r1 = _china_stance_v1("Some text about Europe.", [], "none")
    assert r1["stance_label"] == "Unclassified"
    assert r1["unclassified_reason"] == "TARGET_UNCLEAR"

    # GDELT headline-only stub -> INSUFFICIENT_CONTENT
    gdelt = "China unveils new space mission crew — Source domain: whec.com"
    r2 = _china_stance_v1(gdelt, [_span(gdelt)], "core")
    assert r2["stance_label"] == "Unclassified"
    assert r2["unclassified_reason"] == "INSUFFICIENT_CONTENT"

    # Short body (<120 chars) with 0 lexical cues -> INSUFFICIENT_CONTENT (not Neutral!)
    short = "China announced a new trade meeting in Beijing on Tuesday."
    r3 = _china_stance_v1(short, [_span(short)], "core")
    assert r3["stance_label"] == "Unclassified"
    assert r3["unclassified_reason"] == "INSUFFICIENT_CONTENT"

    # Substantive descriptive body (>=120 chars) with 0 cues -> Neutral
    desc = (
        "China's Ministry of Commerce announced on Thursday that delegations from Beijing and Brussels "
        "held scheduled technical consultations on bilateral trade procedures and customs documentation."
    )
    r4 = _china_stance_v1(desc, [_span(desc)], "core")
    assert r4["stance_label"] == "Neutral"
    assert r4["unclassified_reason"] is None

    # Mixed cues -> MIXED_STANCE
    mixed = "China showed strong growth and cooperation but also faced criticism and sanctions over disputes."
    r5 = _china_stance_v1(mixed, [_span(mixed)], "core")
    assert r5["stance_label"] == "Unclassified"
    assert r5["unclassified_reason"] == "MIXED_STANCE"


def test_service_validation_sets_extraction_failure_and_preserves_contract() -> None:
    art = _dummy_article(quality_status="fetch_failed")
    structured = {
        "schema_version": "article_analysis_v1.0",
        "topics_v1": [],
        "china_stance": {
            "target": "china_mainland",
            "stance_label": "Unclassified",
            "expression_owner": "unclear",
            "stance_confidence": 0.0,
            "stance_evidence": [],
            "reasoning": "",
        },
    }
    enriched = validate_and_enrich_article_intelligence(
        structured,
        article=art,
        article_version_id="v1",
        content_clean="",
        spans=[],
        relevance=_relevance("core"),
        provider="deepseek",
        model_name="deepseek-chat",
        prompt_version=PROMPT_VERSION,
        token_usage=0,
    )
    assert enriched["china_stance"]["unclassified_reason"] == "EXTRACTION_FAILURE"
    ai_stance = enriched["article_intelligence"]["stance"][0]
    assert ai_stance["unclassified_reason"] == "EXTRACTION_FAILURE"


def test_v1_stats_denominator_invariance() -> None:
    t0 = datetime(2026, 11, 26, 0, 0, tzinfo=UTC)
    t1 = datetime(2026, 11, 27, 0, 0, tzinfo=UTC)
    pub = datetime(2026, 11, 26, 8, 0, tzinfo=UTC)
    rows = [
        V1ArticleInput("a1", "s1", "US", pub, china_relevance_level="core", stance_label="Positive", analysis_schema_version="article_analysis_v1.0"),
        V1ArticleInput("a2", "s1", "US", pub, china_relevance_level="core", stance_label="Neutral", analysis_schema_version="article_analysis_v1.0"),
        V1ArticleInput("a3", "s1", "US", pub, china_relevance_level="core", stance_label="Unclassified", analysis_schema_version="article_analysis_v1.0"),
        V1ArticleInput("a4", "s1", "US", pub, china_relevance_level="core", stance_label="Unclassified", analysis_schema_version="article_analysis_v1.0"),
    ]
    snaps = compute_v1_stat_snapshots(rows, period_start=t0, period_end=t1)
    g = next(s for s in snaps if s.scope_type == "GLOBAL")
    assert g.article_count == 4
    assert g.positive_count + g.neutral_count + g.negative_count == 2
    assert g.unclassified_count == 2
    assert g.positive_rate == 0.5
    assert g.neutral_rate == 0.5
    assert g.negative_rate == 0.0
    assert g.stance_coverage_rate == 0.5
