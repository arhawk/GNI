"""Cluster fingerprint cards via deterministic retrieval + identity-aware match."""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Sequence

from gni.events.fingerprint import (
    CONFLICT,
    UNKNOWN,
    FingerprintCard,
    MatchWeights,
    action_keys_soft_compatible,
    build_event_identity,
    classify_field_compare,
    detect_explicit_instance_conflicts,
    explain_relation,
    fingerprint_hash,
    instance_markers_compatible,
    instance_markers_conflict,
    instance_markers_shared,
    rapidfuzz_ratio,
    resolve_relation,
)

# Reliable identity differences that may hard-block a cluster join.
# Diagnostic / background labels are intentionally excluded (UNKNOWN ≠ CONFLICT).
_HARD_IDENTITY_CONFLICTS = frozenset(
    {
        "different_instance_markers",
        "different_policy_instrument",
        "different_official_reference",
        "different_action_stage",
        "different_event_time",
        "different_target",
        "different_object_instance",
        "election_vs_reunification_statement",
        # Actor/action only when both sides present and not soft-compatible;
        # soft/text-only mismatches are handled separately with overlap guards.
        "different_actor",
        "different_action",
    }
)

# Positive evidence that may authorize a partial card to *attach* to a complete cluster.
_PARTIAL_ATTACH_PE = frozenset(
    {
        "shared_hard_news_outcome",
        "near_duplicate_syndication",
    }
)


def _facet_key(card: FingerprintCard) -> tuple[str, str, str, str, str]:
    """Stable per-facet identity so multi-facet articles do not share one home slot."""
    return (
        card.article_id,
        card.action_key or "",
        (card.action_text or "")[:96],
        (card.object_text or "")[:96],
        (card.summary or "")[:96],
    )


def facet_id(card: FingerprintCard) -> str:
    """Stable string id for one article facet (eval / diagnostics)."""
    return "\x1f".join(_facet_key(card))


def _hard_identity_conflicts(conflicts: Sequence[str] | None) -> list[str]:
    return [c for c in (conflicts or []) if c in _HARD_IDENTITY_CONFLICTS]


@dataclass
class FingerprintCluster:
    cards: list[FingerprintCard] = field(default_factory=list)
    conflict_notes: list[str] = field(default_factory=list)
    split_proposals: list[dict[str, Any]] = field(default_factory=list)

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
        return self.representative.actor_key

    @property
    def action_key(self) -> str | None:
        return self.representative.action_key

    @property
    def object_key(self) -> str | None:
        return self.representative.object_key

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
        rep = self.representative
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

    @property
    def representative(self) -> FingerprintCard:
        """Identity-evidence-quality representative (not merely first/longest)."""
        if not self.cards:
            raise ValueError("empty cluster has no representative")
        return max(self.cards, key=_identity_quality_key)

    def refresh_representative(self) -> None:
        """Keep the highest-evidence card at index 0 for stable downstream reads.

        Dedupes by article_id for persistence (one article → one event link) while
        preferring the highest-quality facet when an article contributed multiple.
        """
        if len(self.cards) <= 1:
            return
        best = self.representative
        # Prefer best facet per article; drop weaker same-article facets from the cluster.
        by_article: dict[str, FingerprintCard] = {best.article_id: best}
        for c in self.cards:
            if c.article_id == best.article_id:
                continue
            prev = by_article.get(c.article_id)
            if prev is None or _identity_quality_key(c) > _identity_quality_key(prev):
                by_article[c.article_id] = c
        self.cards = [best] + [c for aid, c in by_article.items() if aid != best.article_id]


def _identity_quality_key(card: FingerprintCard) -> tuple:
    """Higher is better: prefer concrete actor/action/object, time, refs, markers, confidence."""
    ident = build_event_identity(card)
    return (
        1 if card.completeness == "complete" else 0,
        1 if card.actor_key or card.actor_text else 0,
        1 if card.action_key or card.action_text else 0,
        1 if card.object_text or card.target else 0,
        1 if card.event_time is not None else 0,
        1 if ident.instrument or ident.reference_ids else 0,
        len(ident.instance_markers),
        float(card.confidence or 0.0),
        -(len(card.summary or "")),  # prefer concise when ties
        card.article_id,
    )


def _is_false_merge_pair(a: FingerprintCard, b: FingerprintCard) -> bool:
    """Reject keyword/country-only false merges and explicit identity conflicts.

    Aligns with pairwise soft action pairs: VOTE↔APPROVE / DENY↔RESPOND must not be
    re-vetoed here after explain_relation already accepted them. Missing keys are
    UNKNOWN and never treated as hard key conflicts.
    """
    conflicts = detect_explicit_instance_conflicts(a, b)
    hard_hits = _hard_identity_conflicts(conflicts)
    if hard_hits:
        # Actor/action conflicts with strong shared positive evidence may still be evaluated
        # by explain_relation; here we only hard-reject clear instance collisions.
        only_actor = hard_hits == ["different_actor"]
        only_action = hard_hits == ["different_action"]
        if not only_actor and not only_action:
            return True
        toks_a = set((a.object_key or "").split())
        toks_b = set((b.object_key or "").split())
        overlap = len(toks_a & toks_b) / max(len(toks_a | toks_b), 1)
        if only_actor and overlap < 0.5:
            return True
        if only_action and overlap < 0.6:
            return True
    if instance_markers_conflict(a.instance_markers, b.instance_markers):
        return True

    actor_status = classify_field_compare(a.actor_key, b.actor_key)
    if actor_status == CONFLICT:
        toks_a = set((a.object_key or "").split())
        toks_b = set((b.object_key or "").split())
        overlap = len(toks_a & toks_b) / max(len(toks_a | toks_b), 1)
        if overlap < 0.5:
            return True
    elif actor_status == UNKNOWN:
        pass  # missing actor key ≠ hard conflict

    action_status = classify_field_compare(
        a.action_key, b.action_key, soft_pairs=True
    )
    if action_status == CONFLICT:
        toks_a = set((a.object_key or "").split())
        toks_b = set((b.object_key or "").split())
        overlap = len(toks_a & toks_b) / max(len(toks_a | toks_b), 1)
        if overlap < 0.6:
            return True
    elif action_status in {UNKNOWN} or action_keys_soft_compatible(a.action_key, b.action_key):
        # UNKNOWN or soft-compatible (WEAK_MATCH) — do not raw-key veto.
        pass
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
        Retrieval scores are for candidate recall only — never merge confidence.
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

    def retrieval_reasons(self, query: FingerprintCard, other: FingerprintCard) -> list[str]:
        """Explain why a neighbor was recallable (diagnostics only)."""
        reasons: list[str] = []
        if query.actor_key and query.actor_key == other.actor_key:
            reasons.append("shared_actor_key")
        if query.action_key and query.action_key == other.action_key:
            reasons.append("shared_action_key")
        if query.actor_text and other.actor_text and query.actor_text == other.actor_text:
            reasons.append("shared_actor_text")
        shared = instance_markers_shared(query.instance_markers, other.instance_markers)
        if shared:
            reasons.append("shared_instance_markers")
        qtoks, otoks = query.retrieval_tokens(), other.retrieval_tokens()
        if qtoks & otoks:
            reasons.append("token_overlap")
        return reasons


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
    index: RetrievalIndex | None = None,
) -> tuple[bool, dict[str, Any] | None]:
    """Require positive-evidence SAME_EVENT vs representative and core members.

    Returns (ok, split_proposal_or_none). Broad/missing-identity cards cannot bridge
    two distinct concrete identities.
    """
    rep = cluster.representative
    reasons = index.retrieval_reasons(card, rep) if index is not None else []
    explained_rep = explain_relation(
        card, rep, weights=weights, candidate_retrieval_reasons=reasons
    )
    # Optional LLM path only when explicitly enabled for ambiguous pairs.
    rel_rep = str(explained_rep["decision"])
    score_rep = float(explained_rep["confidence"])
    if use_llm and rel_rep == "INSUFFICIENT":
        rel_rep, score_rep = resolve_relation(card, rep, use_llm=True, weights=weights)

    # Only reliable identity differences block; UNKNOWN / diagnostic labels do not.
    hard_vs_rep = _hard_identity_conflicts(explained_rep.get("conflicts"))
    if hard_vs_rep:
        return False, {
            "reason": "identity_conflict_with_representative",
            "card": card.article_id,
            "rep": rep.article_id,
            "conflicts": hard_vs_rep,
            "decision_basis": explained_rep.get("decision_basis"),
        }
    pe_rep = set(explained_rep.get("positive_evidence") or [])
    if "shared_hard_news_outcome" in pe_rep:
        bridge_floor = 0.40
    elif "shared_named_meeting" in pe_rep:
        bridge_floor = 0.55
    elif pe_rep & {
        "near_duplicate_syndication",
        "shared_instance_marker",
        "shared_action_key_instance",
    }:
        bridge_floor = 0.68
    else:
        bridge_floor = 0.72
    if rel_rep != "SAME_EVENT" or score_rep < bridge_floor:
        return False, None
    # Positive evidence must be present on the rep edge (score alone is insufficient).
    if not pe_rep:
        return False, {
            "reason": "no_positive_evidence_vs_representative",
            "card": card.article_id,
            "rep": rep.article_id,
            "decision_basis": explained_rep.get("decision_basis"),
        }

    if len(cluster.cards) == 1:
        return True, None

    agreements = 1
    checked = 0
    for other in cluster.cards[:5]:
        if other.article_id == rep.article_id:
            continue
        # Weak / incomplete members must not alone authorize a bridge.
        if other.completeness != "complete":
            continue
        explained_o = explain_relation(card, other, weights=weights)
        checked += 1
        hard_vs_member = _hard_identity_conflicts(explained_o.get("conflicts"))
        if hard_vs_member:
            return False, {
                "reason": "identity_conflict_with_member",
                "card": card.article_id,
                "member": other.article_id,
                "conflicts": hard_vs_member,
                "decision_basis": explained_o.get("decision_basis"),
            }
        rel_o = str(explained_o["decision"])
        if use_llm and rel_o == "INSUFFICIENT":
            rel_o, _ = resolve_relation(card, other, use_llm=True, weights=weights)
        if rel_o == "SAME_EVENT" and explained_o.get("positive_evidence"):
            agreements += 1
        else:
            return False, {
                "reason": "member_not_same_event",
                "card": card.article_id,
                "member": other.article_id,
                "decision": rel_o,
                "decision_basis": explained_o.get("decision_basis"),
            }
    return (agreements >= 2 or checked == 0), None


def _try_attach_partial(
    card: FingerprintCard,
    clusters: list[FingerprintCluster],
    candidate_cluster_idxs: Sequence[int],
    *,
    weights: MatchWeights | dict[str, float] | None,
    index: RetrievalIndex,
) -> int | None:
    """Attach a partial card to an existing *complete* cluster when pairwise SAME is reliable.

    Partials never authorize merges between two clusters and cannot be a bridge target
    that pulls other cards in (callers skip partial-only reps).
    """
    for ci in candidate_cluster_idxs:
        cl = clusters[ci]
        rep = cl.representative
        # Partials cannot attach to partial-only / incomplete reps (no independent merge auth).
        if not rep.eligible_for_auto_merge:
            continue
        if not instance_markers_compatible(card.instance_markers, rep.instance_markers):
            continue
        if _is_false_merge_pair(card, rep):
            continue
        reasons = index.retrieval_reasons(card, rep)
        explained = explain_relation(
            card, rep, weights=weights, candidate_retrieval_reasons=reasons
        )
        if _hard_identity_conflicts(explained.get("conflicts")):
            continue
        pe = set(explained.get("positive_evidence") or [])
        if explained.get("decision") != "SAME_EVENT":
            continue
        if not (pe & _PARTIAL_ATTACH_PE):
            continue
        # Score floor aligned with hard-news / near-dup bridge floors.
        score = float(explained.get("confidence") or 0.0)
        floor = 0.40 if "shared_hard_news_outcome" in pe else 0.68
        if score < floor:
            continue
        # Confirm vs other complete members so a partial cannot soft-bridge incompatible bags.
        ok_members = True
        for other in cl.cards[:5]:
            if other.article_id == rep.article_id:
                continue
            if other.completeness != "complete":
                continue
            explained_o = explain_relation(card, other, weights=weights)
            if _hard_identity_conflicts(explained_o.get("conflicts")):
                ok_members = False
                break
            if explained_o.get("decision") != "SAME_EVENT":
                ok_members = False
                break
            if not explained_o.get("positive_evidence"):
                ok_members = False
                break
        if not ok_members:
            continue
        cl.cards.append(card)
        cl.refresh_representative()
        return ci
    return None


def cluster_fingerprints(
    cards: list[FingerprintCard],
    *,
    use_llm: bool = True,
    weights: MatchWeights | dict[str, float] | None = None,
    retrieval_limit: int = 40,
) -> list[FingerprintCluster]:
    """Greedy SAME_EVENT clustering with retrieval + identity anti-bridge guard.

    - insufficient / background cards are skipped (background is contextual only).
    - partial cards may *attach* to a complete cluster given reliable pairwise SAME
      (hard-news / near-dup pe) but never independently authorize merges or bridge clusters.
    - complete cards may auto-merge only with positive-evidence SAME_EVENT + bridge checks.
    - Multi-facet articles bind per-facet (not last-write-wins on article_id).
    - Same actor/action keys alone do NOT bypass retrieval; instance markers must agree.
    - Dual concrete identities in a candidate join produce a split proposal, not a merge.
    """
    # Stable order: complete first, then by identity quality (desc), then article id.
    def _order_key(c: FingerprintCard) -> tuple:
        q = _identity_quality_key(c)
        return (
            0 if c.completeness == "complete" else 1 if c.completeness == "partial" else 2,
            tuple(-x for x in q[:-1]),
            q[-1],
        )

    ordered = sorted(cards, key=_order_key)
    index = RetrievalIndex.build(ordered)
    clusters: list[FingerprintCluster] = []
    # Per-facet home: avoids multi-facet article_id last-write-wins (C3).
    facet_home: dict[tuple[str, str, str, str, str], int] = {}

    for card in ordered:
        if card.is_insufficient or card.is_background:
            continue

        neighbors = index.retrieve(card, limit=retrieval_limit)

        def _neighbor_rank(n: FingerprintCard) -> tuple[int, int, str]:
            shared = instance_markers_shared(card.instance_markers, n.instance_markers)
            labeled = 1 if any(not s.startswith("n:") for s in shared) else 0
            any_shared = 1 if shared else 0
            return (-labeled, -any_shared, n.article_id)

        candidate_cluster_idxs: list[int] = []
        seen_cl: set[int] = set()
        for n in sorted(neighbors, key=_neighbor_rank):
            # Bind to the cluster of *this* neighbor facet, not article_id last-write.
            ci = facet_home.get(_facet_key(n))
            if ci is None or ci in seen_cl:
                continue
            seen_cl.add(ci)
            candidate_cluster_idxs.append(ci)

        if not card.eligible_for_auto_merge:
            # C1: attach-only path for partials with reliable pairwise SAME.
            attached = _try_attach_partial(
                card,
                clusters,
                candidate_cluster_idxs,
                weights=weights,
                index=index,
            )
            if attached is not None:
                facet_home[_facet_key(card)] = attached
            else:
                clusters.append(FingerprintCluster(cards=[card]))
                facet_home[_facet_key(card)] = len(clusters) - 1
            continue

        placed = False
        for ci in candidate_cluster_idxs:
            cl = clusters[ci]
            rep = cl.representative
            if not rep.eligible_for_auto_merge:
                continue
            if not instance_markers_compatible(card.instance_markers, rep.instance_markers):
                continue
            if _is_false_merge_pair(card, rep):
                cl.conflict_notes.append(
                    f"blocked_false_merge:{card.article_id}->{rep.article_id}"
                )
                continue
            ok, split_prop = _passes_bridge_check(
                card, cl, use_llm=use_llm, weights=weights, index=index
            )
            if split_prop:
                cl.split_proposals.append(split_prop)
                cl.conflict_notes.append(str(split_prop.get("reason") or "cluster_conflict"))
            if ok:
                cl.cards.append(card)
                cl.refresh_representative()
                facet_home[_facet_key(card)] = ci
                placed = True
                break
        if not placed:
            clusters.append(FingerprintCluster(cards=[card]))
            facet_home[_facet_key(card)] = len(clusters) - 1

    for cl in clusters:
        cl.refresh_representative()
    clusters.sort(key=lambda c: -c.importance_score)
    return clusters


def cluster_stats(clusters: list[FingerprintCluster]) -> dict[str, Any]:
    return {
        "clusters": len(clusters),
        "articles": len({aid for c in clusters for aid in c.article_ids}),
        "multi_article": sum(1 for c in clusters if len(c.article_ids) >= 2),
        "split_proposals": sum(len(c.split_proposals) for c in clusters),
        "conflict_notes": sum(len(c.conflict_notes) for c in clusters),
    }


def pairwise_relations(
    cards: Sequence[FingerprintCard],
    *,
    use_llm: bool = False,
    weights: MatchWeights | dict[str, float] | None = None,
) -> list[dict[str, Any]]:
    """Debug/eval helper: relation matrix over retrieved pairs only (with diagnostics)."""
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
            explained = explain_relation(
                card,
                other,
                weights=weights,
                candidate_retrieval_reasons=index.retrieval_reasons(card, other),
            )
            if use_llm and explained["decision"] == "INSUFFICIENT":
                rel, score = resolve_relation(card, other, use_llm=True, weights=weights)
                explained["decision"] = rel
                explained["confidence"] = score
            out.append(
                {
                    "a": card.article_id,
                    "b": other.article_id,
                    "relation": explained["decision"],
                    "score": explained["confidence"],
                    "positive_evidence": explained.get("positive_evidence") or [],
                    "conflicts": explained.get("conflicts") or [],
                    "missing_identity_fields": explained.get("missing_identity_fields") or [],
                    "decision_basis": explained.get("decision_basis"),
                    "candidate_retrieval_reasons": explained.get("candidate_retrieval_reasons")
                    or [],
                }
            )
    return out
