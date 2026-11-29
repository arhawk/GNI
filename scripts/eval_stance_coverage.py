"""Two-stage Stance Classification Coverage evaluation harness for a daily V1.0 cohort.

Supports:
  1. export  -- Export the 38-article 2026-11-26 cohort to a human review CSV
                (data/annotation/stance_2026-11-26_38.csv).
  2. stage-a -- Re-run the new 5-step DeepSeek prompt + validation on FROZEN stored text
                (read-only against DB unless --persist is passed).
  3. stage-b -- Attempt live full-text extraction (fetch_and_extract) on the same cohort,
                then re-run the new 5-step DeepSeek prompt + validation.
  4. score   -- Compute Positive/Neutral/Negative Precision & Recall, Overall Coverage,
                Unclassified Reason Distribution, and typical before/after cases.

Usage:
    .venv/bin/python scripts/eval_stance_coverage.py export --date 2026-11-26
    .venv/bin/python scripts/eval_stance_coverage.py stage-a --date 2026-11-26
    .venv/bin/python scripts/eval_stance_coverage.py stage-b --date 2026-11-26
    .venv/bin/python scripts/eval_stance_coverage.py score --csv data/annotation/stance_2026-11-26_38.csv
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import select

from gni.analysis.deepseek import PROMPT_VERSION as DEEPSEEK_PROMPT
from gni.analysis.deepseek import analyze_with_fallback
from gni.analysis.l2_fulltext import screen_fulltext
from gni.analysis.l3_spans import extract_china_spans
from gni.analysis.relevance import assess_relevance
from gni.analysis.service import validate_and_enrich_article_intelligence
from gni.analysis.stance_util import extract_v1_china_stance, extract_v1_unclassified_reason
from gni.core.config import get_settings
from gni.infrastructure.db import session_scope
from gni.infrastructure.models import Article, ArticleVersion, Source
from gni.metrics.service import _latest_analyses, run_v1_stat_snapshots
from gni.processing.extractor import fetch_and_extract

TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_DIR = Path("data/annotation")
CSV_FIELDS = [
    "idx",
    "article_id",
    "short_id",
    "country",
    "source_id",
    "language",
    "relevance",
    "quality_status",
    "body_len",
    "url",
    "title",
    "body_excerpt",
    "before_stance",
    "before_raw_label",
    "before_owner",
    "before_conf",
    "before_reasoning",
    "suggested_human_label",
    "suggested_unclassified_reason",
    "suggested_note",
    "human_label",
    "human_unclassified_reason",
    "human_note",
]

# Audited reference suggestions for the 2026-11-26 38-article cohort (editable by human reviewers).
_SUGGESTIONS_BY_PREFIX: dict[str, tuple[str, str, str]] = {
    "022d031e": ("Unclassified", "TARGET_UNCLEAR", "香港火灾周年报道，仅简短提及政府压力，主体为香港而非中国大陆"),
    "035e9563": ("Unclassified", "INSUFFICIENT_CONTENT", "GDELT 仅标题无正文"),
    "11dee2ac": ("Unclassified", "INSUFFICIENT_CONTENT", "GDELT 仅标题无正文"),
    "126a4025": ("Neutral", "", "常规电讯稿客观转述中国国防部发言人关于边境沟通的表态"),
    "3edae007": ("Unclassified", "TARGET_UNCLEAR", "正文讨论印美贸易协议，未提及中国大陆"),
    "45ab3f04": ("Neutral", "", "客观陈述中资控股美国公司向东南亚租赁/出售 Nvidia 芯片的调查报道"),
    "477da186": ("Unclassified", "INSUFFICIENT_CONTENT", "GDELT 仅标题无正文"),
    "672c7dee": ("Unclassified", "TARGET_UNCLEAR", "怀俄明州 140 年前华人洗衣房历史保护故事，与中国大陆无关"),
    "696df9dc": ("Unclassified", "INSUFFICIENT_CONTENT", "GDELT 仅标题无正文"),
    "6c2b8cbf": ("Unclassified", "TARGET_UNCLEAR", "GDELT 仅标题且未提及中国"),
    "74a03ae7": ("Unclassified", "INSUFFICIENT_CONTENT", "GDELT 仅标题无正文"),
    "766af653": ("Neutral", "", "客观播报特朗普对中国及欧盟等贸易伙伴加征新关税"),
    "85ad292c": ("Neutral", "", "Sputnik 客观转述中国外交部敦促日本加快处理遗弃化学武器"),
    "96bcfdaf": ("Unclassified", "TARGET_UNCLEAR", "香港居民悼念火灾遇难者，正文未涉及中国大陆"),
    "9c1e8ebf": ("Unclassified", "TARGET_UNCLEAR", "ADB 批准孟加拉国水务贷款，未提及中国大陆"),
    "9e0a17fc": ("Unclassified", "INSUFFICIENT_CONTENT", "GDELT 仅标题无正文"),
    "a5ac24a1": ("Unclassified", "TARGET_UNCLEAR", "朝鲜核武报道，未提及中国大陆"),
    "b09a5ad1": ("Unclassified", "INSUFFICIENT_CONTENT", "GDELT 仅标题无正文"),
    "c32d72df": ("Neutral", "", "客观陈述美国拟对中国、欧盟、日本加征最高 20% 关税"),
    "c6ed40b3": ("Unclassified", "TARGET_UNCLEAR", "Wired 联想促销优惠券导购文，非中国大陆议题"),
    "c8e3e2d7": ("Unclassified", "TARGET_UNCLEAR", "德里大学藏族难民学生获金奖，未提及中国大陆"),
    "cbf779de": ("Unclassified", "TARGET_UNCLEAR", "亚洲股市（日经/KOSPI/原油）仅标题，未提及中国大陆"),
    "ef3db915": ("Neutral", "", "客观报道美国官员围绕涉华情报指控的分歧，媒体自身无评价倾向"),
    "f000c11f": ("Neutral", "", "客观报道两家公司因涉嫌向中国走私芯片接受审查，无媒体评价"),
    "fce68219": ("Neutral", "", "PBS NewsHour 客观陈述美国对华 20% 关税计划"),
    # 13 previously classified articles
    "07599afa": ("Neutral", "", "客观报道美收紧对华远程访问规则后芯片卖家寻找买家"),
    "13508846": ("Neutral", "", "客观报道中印边境高层会谈"),
    "3b59fc9e": ("Neutral", "", "客观报道特朗普对中欧加征关税"),
    "5a5a00de": ("Neutral", "", "客观报道中联重科发布具身智能挖掘机器人（正面产品新闻非媒体赞扬中国）"),
    "644a6fa9": ("Neutral", "", "客观报道华为商业秘密案庭审裁决（企业负面事件≠媒体对华负面立场）"),
    "7d71084c": ("Neutral", "", "转述美情报机构称某人可能受中方监控，需核实正文是否带媒体定性"),
    "8ef89226": ("Neutral", "", "客观转述中方称中印边境总体稳定"),
    "9b303c02": ("Neutral", "", "说明中企如何在东南亚规避芯片制裁的解释性报道"),
    "9e5e413b": ("Neutral", "", "客观转述中国商务部敦促欧盟解除制裁"),
    "b0aa1507": ("Negative", "", "使用 crackdown targets campaigners 等批评性叙事框架"),
    "d84cc358": ("Negative", "", "使用 prise global trade from China's grip 批评性叙事框架"),
    "e4246471": ("Negative", "", "标题与导语强调美企协助中国获取最先进芯片的安全风险叙事"),
    "ed703f37": ("Negative", "", "China's Soft Espionage 明确采用批评/指责框架"),
}


def _load_cohort(day_str: str) -> list[dict[str, Any]]:
    d = date.fromisoformat(day_str)
    start_utc = datetime(d.year, d.month, d.day, 0, 0, tzinfo=TZ).astimezone(UTC)
    end_utc = (datetime(d.year, d.month, d.day, 0, 0, tzinfo=TZ) + timedelta(days=1)).astimezone(UTC)

    with session_scope() as session:
        res = run_v1_stat_snapshots(session, period_start=start_utc, period_end=end_utc, persist=False)
        g = next(r for r in res["snapshots"] if r["scope_type"] == "GLOBAL")
        aids = list(g["article_ids"])
        arts = {a.id: a for a in session.scalars(select(Article).where(Article.id.in_(aids))).all()}
        sources = {src.id: src for src in session.scalars(select(Source)).all()}
        ana = _latest_analyses(session, aids)
        vers_all = list(session.scalars(select(ArticleVersion).where(ArticleVersion.article_id.in_(aids))).all())
        vers: dict[str, ArticleVersion] = {}
        for v in sorted(vers_all, key=lambda x: getattr(x, "version_no", 0) or 0):
            vers[v.article_id] = v

        cohort: list[dict[str, Any]] = []
        for idx, aid in enumerate(aids, 1):
            a = arts[aid]
            x = ana.get(aid)
            v = vers.get(aid)
            src = sources.get(a.source_id)
            st = (x.structured_result if x else None) or {}
            cs = st.get("china_stance") or {}
            eff = extract_v1_china_stance(st, schema_version=x.schema_version if x else None)
            content = (v.content_clean if v else None) or a.content_clean or ""
            cohort.append(
                {
                    "idx": idx,
                    "article_id": aid,
                    "short_id": aid[:8],
                    "country": src.country_id if src else "",
                    "source_id": a.source_id,
                    "source_cfg": dict(src.config or {}) if src else {},
                    "language": a.language or "en",
                    "relevance": a.china_relevance_level or "",
                    "quality_status": a.quality_status or "",
                    "url": a.url or "",
                    "title": a.title or "",
                    "content": content,
                    "body_len": len(content),
                    "version_id": v.id if v else None,
                    "before_stance": eff,
                    "before_raw_label": cs.get("stance_label") or "",
                    "before_owner": cs.get("expression_owner") or "",
                    "before_conf": cs.get("stance_confidence") if cs.get("stance_confidence") is not None else "",
                    "before_reasoning": cs.get("reasoning") or "",
                    "before_unclassified_reason": extract_v1_unclassified_reason(
                        st, schema_version=x.schema_version if x else None
                    ),
                }
            )
    return cohort


def cmd_export(day_str: str, out_path: Path) -> int:
    cohort = _load_cohort(day_str)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for item in cohort:
            sug_label, sug_reason, sug_note = _SUGGESTIONS_BY_PREFIX.get(item["short_id"], ("", "", ""))
            writer.writerow(
                {
                    "idx": item["idx"],
                    "article_id": item["article_id"],
                    "short_id": item["short_id"],
                    "country": item["country"],
                    "source_id": item["source_id"],
                    "language": item["language"],
                    "relevance": item["relevance"],
                    "quality_status": item["quality_status"],
                    "body_len": item["body_len"],
                    "url": item["url"],
                    "title": item["title"],
                    "body_excerpt": " ".join(item["content"].split())[:500],
                    "before_stance": item["before_stance"],
                    "before_raw_label": item["before_raw_label"],
                    "before_owner": item["before_owner"],
                    "before_conf": item["before_conf"],
                    "before_reasoning": item["before_reasoning"][:400],
                    "suggested_human_label": sug_label,
                    "suggested_unclassified_reason": sug_reason,
                    "suggested_note": sug_note,
                    "human_label": "",
                    "human_unclassified_reason": "",
                    "human_note": "",
                }
            )
    print(f"Exported {len(cohort)} rows to {out_path}")
    return 0


def _run_new_pipeline_on_text(item: dict[str, Any], content: str, quality_status: str) -> dict[str, Any]:
    settings = get_settings()
    l2 = screen_fulltext(
        content,
        title=item["title"],
        title_screening_label=None,
        quality_status=quality_status,
    )
    spans = extract_china_spans(content, l2, language=item["language"])
    valid_n = sum(1 for s in spans if s.validation_status == "valid")
    span_chars = sum(len(s.text_original or "") for s in spans if s.validation_status == "valid")
    relevance = assess_relevance(
        l2,
        title=item["title"],
        span_count=len(spans),
        valid_span_count=valid_n,
        span_char_total=span_chars,
        body_char_total=len(content or ""),
    )
    structured, used_provider, model_name, tokens, _cost = analyze_with_fallback(
        provider_name="deepseek",
        language=item["language"],
        title=item["title"],
        content_clean=content,
        l2_matched_entities=l2.matched_entities,
        spans=spans,
        relevance=relevance,
        settings=settings,
    )
    dummy_art = SimpleNamespace(
        id=item["article_id"],
        title=item["title"],
        language=item["language"],
        quality_status=quality_status,
    )
    enriched = validate_and_enrich_article_intelligence(
        structured,
        article=dummy_art,
        article_version_id=item["version_id"],
        content_clean=content,
        spans=spans,
        relevance=relevance,
        provider=used_provider,
        model_name=model_name,
        prompt_version=DEEPSEEK_PROMPT if used_provider == "deepseek" else "heuristic_v1.0",
        token_usage=tokens,
    )
    cs = enriched.get("china_stance") or {}
    eff = extract_v1_china_stance(enriched, schema_version=enriched.get("schema_version"))
    reason = extract_v1_unclassified_reason(enriched, schema_version=enriched.get("schema_version"))
    return {
        "article_id": item["article_id"],
        "short_id": item["short_id"],
        "title": item["title"],
        "body_len": len(content),
        "quality_status": quality_status,
        "provider": used_provider,
        "prompt_version": cs.get("prompt_version"),
        "eff_stance": eff,
        "raw_label": cs.get("stance_label"),
        "owner": cs.get("expression_owner"),
        "voice_sources": cs.get("voice_sources") or [],
        "unclassified_reason": reason,
        "conf": cs.get("stance_confidence"),
        "reasoning": cs.get("reasoning") or "",
        "ev_count": len(cs.get("stance_evidence") or []),
    }


def cmd_stage_a(day_str: str, out_path: Path) -> int:
    cohort = _load_cohort(day_str)
    results = []
    for i, item in enumerate(cohort, 1):
        rec = _run_new_pipeline_on_text(item, item["content"], item["quality_status"])
        results.append(rec)
        print(
            f"[StageA {i:02d}/{len(cohort)}] {rec['short_id']} "
            f"{item['before_stance']:12s} -> {rec['eff_stance']:12s} "
            f"({rec['unclassified_reason'] or '-'}) conf={rec['conf']}",
            flush=True,
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved Stage A results to {out_path}")
    return 0


def cmd_stage_b(day_str: str, stage_a_path: Path, out_path: Path) -> int:
    cohort = _load_cohort(day_str)
    stage_a_map = {}
    if stage_a_path.exists():
        stage_a_map = {r["article_id"]: r for r in json.loads(stage_a_path.read_text(encoding="utf-8"))}

    results = []
    refetched = 0
    for i, item in enumerate(cohort, 1):
        new_content = item["content"]
        new_q = item["quality_status"]
        fetched_ok = False
        if item["url"]:
            try:
                ext = fetch_and_extract(item["url"], item["source_cfg"])
                if ext.content_clean and len(ext.content_clean) > len(item["content"]) + 100:
                    new_content = ext.content_clean
                    new_q = "processed"
                    fetched_ok = True
                    refetched += 1
            except Exception as exc:  # noqa: BLE001
                print(f"[StageB {i:02d}] {item['short_id']} fetch error: {str(exc)[:80]}", flush=True)

        if fetched_ok or item["article_id"] not in stage_a_map:
            rec = _run_new_pipeline_on_text(item, new_content, new_q)
            rec["refetched"] = fetched_ok
        else:
            rec = dict(stage_a_map[item["article_id"]])
            rec["refetched"] = False
        results.append(rec)
        print(
            f"[StageB {i:02d}/{len(cohort)}] {rec['short_id']} refetched={rec['refetched']} len={rec['body_len']} "
            f"-> {rec['eff_stance']:12s} ({rec['unclassified_reason'] or '-'})",
            flush=True,
        )
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"Saved Stage B results to {out_path} (refetched full text: {refetched}/{len(cohort)})")
    return 0


def _compute_metrics(preds: dict[str, str], truth: dict[str, str]) -> dict[str, Any]:
    total = len(truth)
    classified = sum(1 for v in preds.values() if v in {"Positive", "Neutral", "Negative"})
    coverage = round(classified / total, 4) if total else 0.0
    per_class: dict[str, dict[str, Any]] = {}
    for cls in ("Positive", "Neutral", "Negative"):
        tp = sum(1 for k, t in truth.items() if t == cls and preds.get(k) == cls)
        fp = sum(1 for k, t in truth.items() if t != cls and preds.get(k) == cls)
        fn = sum(1 for k, t in truth.items() if t == cls and preds.get(k) != cls)
        prec = round(tp / (tp + fp), 4) if (tp + fp) else None
        rec = round(tp / (tp + fn), 4) if (tp + fn) else None
        per_class[cls] = {"tp": tp, "fp": fp, "fn": fn, "precision": prec, "recall": rec}
    exact = sum(1 for k, t in truth.items() if preds.get(k) == t)
    return {
        "total": total,
        "classified": classified,
        "unclassified": total - classified,
        "coverage_rate": coverage,
        "overall_exact_accuracy": round(exact / total, 4) if total else 0.0,
        "per_class": per_class,
    }


def cmd_score(csv_path: Path, stage_a_path: Path, stage_b_path: Path, use_suggested: bool) -> int:
    rows = list(csv.DictReader(csv_path.open("r", encoding="utf-8")))
    truth: dict[str, str] = {}
    used_human = 0
    for r in rows:
        hl = (r.get("human_label") or "").strip()
        if hl:
            truth[r["article_id"]] = hl
            used_human += 1
        elif use_suggested and (r.get("suggested_human_label") or "").strip():
            truth[r["article_id"]] = r["suggested_human_label"].strip()

    if len(truth) < len(rows):
        print(
            f"Only {len(truth)}/{len(rows)} rows have human_label. "
            "Fill human_label in CSV or pass --use-suggested for provisional reference scoring."
        )
        return 1

    before_preds = {r["article_id"]: r["before_stance"] for r in rows}
    report: dict[str, Any] = {
        "ground_truth_source": "human_confirmed" if used_human == len(rows) else f"provisional_suggested (human={used_human}/{len(rows)})",
        "before": _compute_metrics(before_preds, truth),
    }

    for tag, path in (("stage_a", stage_a_path), ("stage_b", stage_b_path)):
        if not path.exists():
            continue
        recs = json.loads(path.read_text(encoding="utf-8"))
        preds = {r["article_id"]: r["eff_stance"] for r in recs}
        reasons = Counter(r["unclassified_reason"] or "NONE" for r in recs if r["eff_stance"] == "Unclassified")
        m = _compute_metrics(preds, truth)
        m["unclassified_reason_distribution"] = dict(reasons)
        report[tag] = m

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate GNI Stance Classification Coverage.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_exp = sub.add_parser("export")
    p_exp.add_argument("--date", default="2026-11-26")
    p_exp.add_argument("--out", default=str(DEFAULT_DIR / "stance_2026-11-26_38.csv"))

    p_a = sub.add_parser("stage-a")
    p_a.add_argument("--date", default="2026-11-26")
    p_a.add_argument("--out", default=str(DEFAULT_DIR / "stage_a_results.json"))

    p_b = sub.add_parser("stage-b")
    p_b.add_argument("--date", default="2026-11-26")
    p_b.add_argument("--stage-a", default=str(DEFAULT_DIR / "stage_a_results.json"))
    p_b.add_argument("--out", default=str(DEFAULT_DIR / "stage_b_results.json"))

    p_sc = sub.add_parser("score")
    p_sc.add_argument("--csv", default=str(DEFAULT_DIR / "stance_2026-11-26_38.csv"))
    p_sc.add_argument("--stage-a", default=str(DEFAULT_DIR / "stage_a_results.json"))
    p_sc.add_argument("--stage-b", default=str(DEFAULT_DIR / "stage_b_results.json"))
    p_sc.add_argument("--use-suggested", action="store_true")

    args = parser.parse_args()
    if args.cmd == "export":
        return cmd_export(args.date, Path(args.out))
    if args.cmd == "stage-a":
        return cmd_stage_a(args.date, Path(args.out))
    if args.cmd == "stage-b":
        return cmd_stage_b(args.date, Path(args.stage_a), Path(args.out))
    return cmd_score(Path(args.csv), Path(args.stage_a), Path(args.stage_b), args.use_suggested)


if __name__ == "__main__":
    sys.exit(main())
