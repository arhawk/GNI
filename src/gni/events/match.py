"""Cluster fingerprint cards via deterministic retrieval + rule match (+ optional LLM)."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Sequence

from gni.events.fingerprint import (
    FingerprintCard,
    MatchWeights,
    fingerprint_hash,
    instance_markers_compatible,
    instance_markers_conflict,
    instance_markers_shared,
    rapidfuzz_ratio,
    resolve_relation,
    rule_relation,
)


@dataclass
class FingerprintCluster:
    cards: list[FingerprintCard] = field(default_factory=list)

    @property
    def article_ids(self) -> list[str]:
        seen: set[str] = set()
        out: list[str] = []
        for c in self.cards:
            if c.article_id not in seen:
                seen.add(c.article_id)
                out.append(c.article_id)
        return out

    @property
    def title(self) -> str:
        best = max(self.cards, key=lambda c: c.confidence)
        return (best.summary or best.object or "Untitled event")[:280]

    @property
    def actor_key(self) -> str | None:
        return self.cards[0].actor_key

    @property
    def action_key(self) -> str | None:
        return self.cards[0].action_key

    @property
    def object_key(self) -> str | None:
        return self.cards[0].object_key

    @property
    def event_time(self) -> datetime | None:
        """True event/announce time only — never fill from published_at."""
        times = [c.event_time for c in self.cards if c.event_time]
        return min(times) if times else None

    @property
    def window_start(self) -> datetime | None:
        """Article coverage window; may use published_at for span only."""
        times: list[datetime] = []
        for c in self.cards:
            t, _ = c.match_time
            if t:
                times.append(t)
        return min(times) if times else None

    @property
    def window_end(self) -> datetime | None:
        times: list[datetime] = []
        for c in self.cards:
            t, _ = c.match_time
            if t:
                times.append(t)
        return max(times) if times else None

    @property
    def location_label(self) -> str | None:
        for c in self.cards:
            if c.location_label:
                return c.location_label
        return None

    @property
    def location_country_id(self) -> str | None:
        for c in self.cards:
            if c.location_country_id:
                return c.location_country_id
        return None

    @property
    def importance_score(self) -> float:
        n = len(self.article_ids)
        conf = sum(c.confidence for c in self.cards) / max(len(self.cards), 1)
        return round(min(1.0, 0.35 + 0.1 * n + 0.3 * conf), 4)

    @property
    def fingerprint_hash(self) -> str:
        rep = self.cards[0]
        return fingerprint_hash(
            self.actor_key,
            self.action_key,
            self.object_key,
            self.event_time,
            actor_text=rep.actor_text,
            action_text=rep.action_text,
        )

    @property
    def high_confidence(self) -> bool:
        return self.importance_score >= 0.75 and len(self.article_ids) >= 2


def _is_false_merge_pair(a: FingerprintCard, b: FingerprintCard) -> bool:
    """Reject keyword/country-only false merges and distinct-instance collisions."""
    if instance_markers_conflict(a.instance_markers, b.instance_markers):
        return True
    if a.actor_key and b.actor_key and a.actor_key != b.actor_key:
        toks_a = set((a.object_key or "").split())
        toks_b = set((b.object_key or "").split())
        overlap = len(toks_a & toks_b) / max(len(toks_a | toks_b), 1)
        if overlap < 0.5:
            return True
    if a.action_key and b.action_key and a.action_key != b.action_key:
        toks_a = set((a.object_key or "").split())
        toks_b = set((b.object_key or "").split())
        overlap = len(toks_a & toks_b) / max(len(toks_a | toks_b), 1)
        if overlap < 0.6:
            return True
    return False


@dataclass
class RetrievalIndex:
    """Lightweight in-memory inverted index for bounded candidate retrieval (no embeddings)."""

    cards: list[FingerprintCard] = field(default_factory=list)
    _postings: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    _by_actor_key: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    _by_action_key: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    _by_actor_text: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))
    _by_instance: dict[str, set[int]] = field(default_factory=lambda: defaultdict(set))

    @classmethod
    def build(cls, cards: Sequence[FingerprintCard]) -> RetrievalIndex:
        idx = cls(cards=list(cards))
        for i, card in enumerate(idx.cards):
            if not card.eligible_for_retrieval:
                continue
            if card.actor_key:
                idx._by_actor_key[card.actor_key].add(i)
            if card.action_key:
                idx._by_action_key[card.action_key].add(i)
            if card.actor_text:
                idx._by_actor_text[card.actor_text].add(i)
            for m in card.instance_markers:
                idx._by_instance[m].add(i)
            for tok in card.retrieval_tokens():
                idx._postings[tok].add(i)
        return idx

    def retrieve(
        self,
        query: FingerprintCard,
        *,
        limit: int = 40,
        exclude_article_ids: set[str] | None = None,
    ) -> list[FingerprintCard]:
        """Bounded retrieval via exact keys + normalized token overlap + instance markers.

        Same-instance neighbors are strongly preferred so NL synonym partners are not
        crowded out by same-wording cross-instance clones.
        """
        if not query.eligible_for_retrieval:
            return []
        scores: dict[int, float] = defaultdict(float)
        q_markers = query.instance_markers

        if query.actor_key:
            for i in self._by_actor_key.get(query.actor_key, ()):
                scores[i] += 2.0
        if query.action_key:
            for i in self._by_action_key.get(query.action_key, ()):
                scores[i] += 2.0
        if query.actor_text:
            for i in self._by_actor_text.get(query.actor_text, ()):
                scores[i] += 2.5
        for m in q_markers:
            # Prefer labeled instance keys (batch:N) over bare n:N.
            boost = 6.0 if not str(m).startswith("n:") else 2.0
            for i in self._by_instance.get(m, ()):
                scores[i] += boost
        for tok in query.retrieval_tokens():
            for i in self._postings.get(tok, ()):
                scores[i] += 1.0

        # Soft action-phrase expansion within same-actor bucket (helps NL synonyms).
        actor_bucket: set[int] = set()
        if query.actor_key:
            actor_bucket |= self._by_actor_key.get(query.actor_key, set())
        if query.actor_text:
            actor_bucket |= self._by_actor_text.get(query.actor_text, set())
        for i in actor_bucket:
            other = self.cards[i]
            if other.article_id == query.article_id:
                continue
            if instance_markers_conflict(q_markers, other.instance_markers):
                scores[i] -= 12.0
                continue
            shared = instance_markers_shared(q_markers, other.instance_markers)
            if shared:
                scores[i] += 4.0 if any(not s.startswith("n:") for s in shared) else 1.5
            if not query.action_key or not other.action_key:
                ar = rapidfuzz_ratio(query.action_text, other.action_text)
                if ar >= 0.45:
                    scores[i] += 3.0 * ar

        exclude = exclude_article_ids or set()
        ranked = sorted(scores.items(), key=lambda kv: -kv[1])
        out: list[FingerprintCard] = []
        for i, sc in ranked:
            if sc <= 0:
                continue
            card = self.cards[i]
            if card.article_id == query.article_id:
                continue
            if card.article_id in exclude:
                continue
            if not card.eligible_for_retrieval:
                continue
            if instance_markers_conflict(q_markers, card.instance_markers):
                continue
            out.append(card)
            if len(out) >= limit:
                break
        return out


def retrieve_candidates(
    query: FingerprintCard,
    pool: Sequence[FingerprintCard],
    *,
    limit: int = 40,
) -> list[FingerprintCard]:
    """Public helper: build a one-shot index over `pool` and retrieve neighbors for `query`."""
    idx = RetrievalIndex.build(pool)
    return idx.retrieve(query, limit=limit)


def _passes_bridge_check(
    card: FingerprintCard,
    cluster: FingerprintCluster,
    *,
    use_llm: bool,
    weights: MatchWeights | dict[str, float] | None,
) -> bool:
    """Require SAME_EVENT vs representative and (when multi-member) every checked member."""
    rep = cluster.cards[0]
    if instance_markers_conflict(card.instance_markers, rep.instance_markers):
        return False
    rel_rep, score_rep = resolve_relation(card, rep, use_llm=use_llm, weights=weights)
    if rel_rep != "SAME_EVENT" or score_rep < 0.72:
        return False
    if len(cluster.cards) == 1:
        return True
    # Check against additional members to block bridge merges.
    # Only SAME_EVENT agreements count; RELATED/TOPIC/UNRELATED against any member vetoes.
    agreements = 1
    checked = 0
    for other in cluster.cards[1:5]:
        if instance_markers_conflict(card.instance_markers, other.instance_markers):
            return False
        rel_o, _ = resolve_relation(card, other, use_llm=use_llm, weights=weights)
        checked += 1
        if rel_o == "SAME_EVENT":
            agreements += 1
        else:
            # Any non-SAME relation to an existing member blocks transitive chaining.
            return False
    return agreements >= 2 or checked == 0


def cluster_fingerprints(
    cards: list[FingerprintCard],
    *,
    use_llm: bool = True,
    weights: MatchWeights | dict[str, float] | None = None,
    retrieval_limit: int = 40,
) -> list[FingerprintCluster]:
    """Greedy SAME_EVENT clustering with retrieval + anti-bridge guard.

    - insufficient / background cards are skipped (background is contextual only).
    - partial cards are eligible for retrieval but never auto-merged into multi-card clusters.
    - complete cards may auto-merge when relation is SAME_EVENT and bridge checks pass.
    - Same actor/action keys alone do NOT bypass retrieval; instance markers must agree.
    """
    # Stable order: complete first, then by confidence, then article id.
    ordered = sorted(
        cards,
        key=lambda c: (
            0 if c.completeness == "complete" else 1 if c.completeness == "partial" else 2,
            -(c.confidence or 0.0),
            c.article_id,
        ),
    )
    index = RetrievalIndex.build(ordered)
    clusters: list[FingerprintCluster] = []
    # article_id → cluster index for O(1) neighbor→cluster lookup
    home: dict[str, int] = {}

    for card in ordered:
        if card.is_insufficient or card.is_background:
            continue
        if not card.eligible_for_auto_merge:
            # Partial: retrieval-visible singleton only — never auto-merge.
            clusters.append(FingerprintCluster(cards=[card]))
            home[card.article_id] = len(clusters) - 1
            continue

        neighbors = index.retrieve(card, limit=retrieval_limit)
        placed = False
        # Prefer neighbors that share instance markers (same batch/round/N).
        def _neighbor_rank(n: FingerprintCard) -> tuple[int, str]:
            shared = instance_markers_shared(card.instance_markers, n.instance_markers)
            labeled = 1 if any(not s.startswith("n:") for s in shared) else 0
            any_shared = 1 if shared else 0
            return (-labeled, -any_shared, n.article_id)

        candidate_cluster_idxs: list[int] = []
        seen_cl: set[int] = set()
        for n in sorted(neighbors, key=_neighbor_rank):
            ci = home.get(n.article_id)
            if ci is None or ci in seen_cl:
                continue
            seen_cl.add(ci)
            candidate_cluster_idxs.append(ci)

        for ci in candidate_cluster_idxs:
            cl = clusters[ci]
            rep = cl.cards[0]
            if not rep.eligible_for_auto_merge:
                continue
            if not instance_markers_compatible(card.instance_markers, rep.instance_markers):
                continue
            if _is_false_merge_pair(card, rep):
                continue
            if _passes_bridge_check(card, cl, use_llm=use_llm, weights=weights):
                cl.cards.append(card)
                home[card.article_id] = ci
                placed = True
                break
        if not placed:
            clusters.append(FingerprintCluster(cards=[card]))
            home[card.article_id] = len(clusters) - 1

    clusters.sort(key=lambda c: -c.importance_score)
    return clusters


def cluster_stats(clusters: list[FingerprintCluster]) -> dict[str, Any]:
    return {
        "clusters": len(clusters),
        "articles": len({aid for c in clusters for aid in c.article_ids}),
        "multi_article": sum(1 for c in clusters if len(c.article_ids) >= 2),
    }


def pairwise_relations(
    cards: Sequence[FingerprintCard],
    *,
    use_llm: bool = False,
    weights: MatchWeights | dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Debug/eval helper: relation matrix over retrieved pairs only."""
    index = RetrievalIndex.build(cards)
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for card in cards:
        if not card.eligible_for_retrieval:
            continue
        for other in index.retrieve(card, limit=20):
            pair = tuple(sorted([card.article_id, other.article_id]))
            if pair in seen:
                continue
            seen.add(pair)
            rel, score = rule_relation(card, other, weights=weights)
            out.append(
                {
                    "a": card.article_id,
                    "b": other.article_id,
                    "relation": rel,
                    "score": score,
                }
            )
    return out
