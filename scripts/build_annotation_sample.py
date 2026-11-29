"""Build a blank human-annotation sampling sheet from the real database (Phase 5 quality validation).

This script ONLY samples items and writes an empty annotation CSV plus a manifest.
It does not label anything: the ``label_*`` and ``label_note`` columns are intentionally blank for
human annotators. Sampling is seeded so the same sheet can be regenerated for audit.

Default buckets (targets are configurable with --n-<bucket>):
  relevance        100  article china-relevance decision (system value = china_relevance_level)
  stance           100  article China stance (system value = V1 stance label)
  topic            100  article primary topic (system value = primary topic id)
  event_merge       50  article pairs placed in the same event (system value = same event)
  narrative_cluster 30  narrative evidence rows (system value = frame / cluster)
  assessment_finding 10 LLM finding rows from cached report narrative tasks (system value = information_type)

Usage:
    .venv/bin/python scripts/build_annotation_sample.py --out data/annotation/sample_v1.csv --seed 20261129
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import sys
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from gni.analysis.stance_util import extract_v1_china_stance, extract_v1_topics
from gni.infrastructure.db import session_scope
from gni.infrastructure.models import (
    Article,
    EventArticle,
    EventNarrativeEvidence,
    ReportNarrativeTask,
    Source,
)
from gni.metrics.service import _latest_analyses

CSV_COLUMNS = [
    "bucket",
    "item_id",
    "article_id",
    "source_name",
    "published_at",
    "text_excerpt",
    "system_value",
    "system_detail",
    "label_value",
    "label_note",
]

DEFAULT_TARGETS = {
    "relevance": 100,
    "stance": 100,
    "topic": 100,
    "event_merge": 50,
    "narrative_cluster": 30,
    "assessment_finding": 10,
}


def _excerpt(text: str | None, limit: int = 240) -> str:
    return " ".join((text or "").split())[:limit]


def _sample(rng: random.Random, population: list[Any], n: int) -> list[Any]:
    if n <= 0 or not population:
        return []
    return rng.sample(population, min(n, len(population)))


def _article_rows(session, rng: random.Random, targets: dict[str, int]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    articles = [a for a in session.scalars(select(Article)).all() if not a.exclude_from_metrics]
    sources = {s.id: s for s in session.scalars(select(Source)).all()}
    analyses = _latest_analyses(session, [a.id for a in articles])
    counts: dict[str, int] = {}
    rows: list[dict[str, Any]] = []

    def base(a: Article, bucket: str, system_value: str, system_detail: str) -> dict[str, Any]:
        src = sources.get(a.source_id)
        return {
            "bucket": bucket,
            "item_id": f"{bucket}:{a.id}",
            "article_id": a.id,
            "source_name": src.name if src else "",
            "published_at": a.published_at.isoformat() if a.published_at else "",
            "text_excerpt": _excerpt(a.title),
            "system_value": system_value,
            "system_detail": system_detail,
            "label_value": "",
            "label_note": "",
        }

    relevance_pool = [a for a in articles if a.china_relevance_level]
    picked = _sample(rng, relevance_pool, targets["relevance"])
    counts["relevance"] = len(picked)
    for a in picked:
        rows.append(base(a, "relevance", str(a.china_relevance_level), ""))

    stance_pool, topic_pool = [], []
    for a in articles:
        ana = analyses.get(a.id)
        if not ana:
            continue
        structured = ana.structured_result or {}
        stance = extract_v1_china_stance(structured, schema_version=ana.schema_version)
        if stance and stance != "Unclassified":
            stance_pool.append((a, stance))
        topics = extract_v1_topics(structured, schema_version=ana.schema_version)
        if topics:
            topic_pool.append((a, topics[0]))

    picked_stance = _sample(rng, stance_pool, targets["stance"])
    counts["stance"] = len(picked_stance)
    for a, stance in picked_stance:
        rows.append(base(a, "stance", str(stance), ""))

    picked_topic = _sample(rng, topic_pool, targets["topic"])
    counts["topic"] = len(picked_topic)
    for a, topic in picked_topic:
        rows.append(base(a, "topic", str(topic), ""))
    return rows, counts


def _event_merge_rows(session, rng: random.Random, target: int) -> tuple[list[dict[str, Any]], int]:
    links = list(session.scalars(select(EventArticle)).all())
    by_event: dict[str, list[str]] = defaultdict(list)
    for lk in links:
        by_event[lk.event_id].append(lk.article_id)
    pairs: list[tuple[str, str, str]] = []
    for event_id, aids in by_event.items():
        uniq = sorted(set(aids))
        for i in range(len(uniq) - 1):
            pairs.append((event_id, uniq[i], uniq[i + 1]))
    picked = _sample(rng, pairs, target)
    rows: list[dict[str, Any]] = []
    for event_id, a1, a2 in picked:
        rows.append(
            {
                "bucket": "event_merge",
                "item_id": f"event_merge:{event_id}:{a1}:{a2}",
                "article_id": f"{a1}|{a2}",
                "source_name": "",
                "published_at": "",
                "text_excerpt": "",
                "system_value": "same_event",
                "system_detail": f"event_id={event_id}",
                "label_value": "",
                "label_note": "",
            }
        )
    return rows, len(picked)


def _narrative_rows(session, rng: random.Random, target: int) -> tuple[list[dict[str, Any]], int]:
    evidence = [e for e in session.scalars(select(EventNarrativeEvidence)).all() if e.quote]
    picked = _sample(rng, evidence, target)
    rows = [
        {
            "bucket": "narrative_cluster",
            "item_id": f"narrative_cluster:{e.id}",
            "article_id": e.article_id,
            "source_name": "",
            "published_at": "",
            "text_excerpt": _excerpt(e.quote, 300),
            "system_value": e.narrative_cluster_id,
            "system_detail": "",
            "label_value": "",
            "label_note": "",
        }
        for e in picked
    ]
    return rows, len(picked)


def _finding_rows(session, rng: random.Random, target: int) -> tuple[list[dict[str, Any]], int]:
    tasks = list(
        session.scalars(select(ReportNarrativeTask).where(ReportNarrativeTask.validated_output.is_not(None))).all()
    )
    findings: list[tuple[ReportNarrativeTask, dict[str, Any]]] = []
    for t in tasks:
        out = t.validated_output if isinstance(t.validated_output, dict) else {}
        for f in out.get("key_findings") or []:
            if isinstance(f, dict):
                findings.append((t, f))
    picked = _sample(rng, findings, target)
    rows = [
        {
            "bucket": "assessment_finding",
            "item_id": f"assessment_finding:{t.id}:{idx}",
            "article_id": "",
            "source_name": t.task_type,
            "published_at": t.period,
            "text_excerpt": _excerpt(str(f.get("title") or "") + " " + str(f.get("conclusion") or f.get("finding_summary") or ""), 300),
            "system_value": str(f.get("information_type") or f.get("classification") or ""),
            "system_detail": f"evidence_refs={len(f.get('evidence_refs') or [])}",
            "label_value": "",
            "label_note": "",
        }
        for idx, (t, f) in enumerate(picked)
    ]
    return rows, len(picked)


def build_sample(out_path: Path, seed: int, targets: dict[str, int]) -> dict[str, Any]:
    rng = random.Random(seed)
    with session_scope() as session:
        article_rows, article_counts = _article_rows(session, rng, targets)
        merge_rows, merge_n = _event_merge_rows(session, rng, targets["event_merge"])
        narr_rows, narr_n = _narrative_rows(session, rng, targets["narrative_cluster"])
        finding_rows, finding_n = _finding_rows(session, rng, targets["assessment_finding"])

    all_rows = article_rows + merge_rows + narr_rows + finding_rows
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=CSV_COLUMNS)
        writer.writeheader()
        writer.writerows(all_rows)

    counts = {
        **article_counts,
        "event_merge": merge_n,
        "narrative_cluster": narr_n,
        "assessment_finding": finding_n,
    }
    manifest = {
        "generated_at": datetime.now(UTC).isoformat(),
        "seed": seed,
        "targets": targets,
        "sampled": counts,
        "total_rows": len(all_rows),
        "csv": str(out_path),
        "note": "system_value is a machine output, not ground truth. Only label_value/label_note are for human annotators.",
    }
    manifest_path = out_path.with_suffix(".manifest.json")
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description="Build a blank annotation sampling sheet from the database.")
    parser.add_argument("--out", default="data/annotation/sample_v1.csv", help="Output CSV path.")
    parser.add_argument("--seed", type=int, default=20261129, help="Random seed for reproducible sampling.")
    for bucket, default in DEFAULT_TARGETS.items():
        parser.add_argument(f"--n-{bucket.replace('_', '-')}", type=int, default=default, dest=f"n_{bucket}")
    args = parser.parse_args()
    targets = {bucket: getattr(args, f"n_{bucket}") for bucket in DEFAULT_TARGETS}
    manifest = build_sample(Path(args.out), args.seed, targets)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
