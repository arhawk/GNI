"""Event Fingerprint normalize + deterministic match scoring (Phase B)."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Sequence

import yaml

try:
    from rapidfuzz import fuzz as _rf_fuzz
except ImportError:  # pragma: no cover - optional at import; tests install rapidfuzz
    _rf_fuzz = None

STOPWORDS = frozenset(
    {
        "a",
        "an",
        "the",
        "and",
        "or",
        "of",
        "to",
        "in",
        "on",
        "for",
        "with",
        "from",
        "by",
        "as",
        "at",
        "is",
        "are",
        "was",
        "were",
        "be",
        "been",
        "its",
        "their",
        "his",
        "her",
        "over",
        "amid",
        "after",
        "before",
        "into",
        "about",
        "says",
        "say",
        "said",
        "new",
        "china",
        "chinese",
        "beijing",
    }
)

# Light inflection map for safe English verb/noun stems used in action phrases.
_INFLECT_MAP = {
    "announces": "announce",
    "announced": "announce",
    "announcing": "announce",
    "unveils": "unveil",
    "unveiled": "unveil",
    "signs": "sign",
    "signed": "sign",
    "signing": "sign",
    "launches": "launch",
    "launched": "launch",
    "approves": "approve",
    "approved": "approve",
    "sanctions": "sanction",
    "sanctioned": "sanction",
    "warns": "warn",
    "warned": "warn",
    "accuses": "accuse",
    "accused": "accuse",
    "meets": "meet",
    "met": "meet",
    "visits": "visit",
    "visited": "visit",
    "invests": "invest",
    "invested": "invest",
    "responds": "respond",
    "responded": "respond",
    "imposes": "impose",
    "imposed": "impose",
    "bans": "ban",
    "banned": "ban",
    "buying": "buy",
    "buys": "buy",
    "bought": "buy",
    "purchasing": "purchase",
    "purchases": "purchase",
    "purchased": "purchase",
    "denies": "deny",
    "denied": "deny",
    "denying": "deny",
    "votes": "vote",
    "voted": "vote",
    "voting": "vote",
    "elects": "elect",
    "elected": "elect",
    "elections": "election",
    "holds": "hold",
    "held": "hold",
    "holding": "hold",
}

ACTOR_ALIASES: dict[str, str] = {
    "china": "china",
    "chinese": "china",
    "beijing": "china",
    "prc": "china",
    "中国": "china",
    "中方": "china",
    "北京": "china",
    "united states": "us",
    "u.s.": "us",
    "u.s": "us",
    "usa": "us",
    "us": "us",
    "washington": "us",
    "white house": "us",
    "美国": "us",
    "美方": "us",
    "华盛顿": "us",
    "russia": "russia",
    "moscow": "russia",
    "kremlin": "russia",
    "俄国": "russia",
    "俄罗斯": "russia",
    "莫斯科": "russia",
    "eu": "eu",
    "european union": "eu",
    "brussels": "eu",
    "欧盟": "eu",
    "germany": "germany",
    "berlin": "germany",
    "德国": "germany",
    "deutschland": "germany",
    "india": "india",
    "new delhi": "india",
    "印度": "india",
    "australia": "australia",
    "canberra": "australia",
    "澳大利亚": "australia",
    "japan": "japan",
    "tokyo": "japan",
    "日本": "japan",
    "uk": "uk",
    "britain": "uk",
    "london": "uk",
    "英国": "uk",
    "france": "france",
    "paris": "france",
    "法国": "france",
}

TIME_WINDOW = timedelta(hours=72)
SAME_THRESHOLD = 0.72
# Near-duplicate syndication may clear SAME_EVENT slightly below the generic bar
# once positive near-dup evidence is present (still requires no hard instance conflicts).
NEAR_DUP_SAME_THRESHOLD = 0.68
# Cross-language hard-news outcome clusters (election/referendum) often score lower
# because object fields fragment; still require shared_hard_news_outcome evidence.
HARD_NEWS_SAME_THRESHOLD = 0.40
NAMED_MEETING_SAME_THRESHOLD = 0.55
AUTO_LINK_THRESHOLD = 0.78
AMBIGUOUS_LOW = 0.45
AMBIGUOUS_HIGH = 0.72
NEAR_DUP_TITLE_THRESHOLD = 0.90
NEAR_DUP_SUMMARY_THRESHOLD = 0.88
NEAR_DUP_BLOB_THRESHOLD = 0.84

# Configurable match weights (actor / action / object / time / summary).
DEFAULT_MATCH_WEIGHTS: dict[str, float] = {
    "actor": 0.25,
    "action": 0.30,
    "object": 0.25,
    "time": 0.10,
    "summary": 0.10,
}

Completeness = str  # complete | partial | insufficient | background
Relation = str  # SAME_EVENT | RELATED_SUB_EVENT | SAME_TOPIC_DIFFERENT_EVENT | UNRELATED | INSUFFICIENT

# Field-level identity compare statuses (P1). Missing/unknown must not auto-upgrade to CONFLICT.
MATCH = "MATCH"
CONFLICT = "CONFLICT"
UNKNOWN = "UNKNOWN"
WEAK_MATCH = "WEAK_MATCH"
FieldCompareStatus = str  # MATCH | CONFLICT | UNKNOWN | WEAK_MATCH

# Reliable identity differences that may hard-block a join (pairwise + cluster).
# Diagnostic / background labels are intentionally excluded (UNKNOWN ≠ CONFLICT).
HARD_IDENTITY_CONFLICTS = frozenset(
    {
        "different_instance_markers",
        "different_policy_instrument",
        "different_official_reference",
        "different_action_stage",
        "different_event_time",
        "different_target",
        "different_object_instance",
        "election_vs_reunification_statement",
        "different_actor",
        "different_action",
    }
)

CANDIDATE_SCHEMA_VERSION = "event_fingerprint_v0.2"


@dataclass(frozen=True)
class IdentityDecision:
    """Canonical pairwise identity gate shared by scoring and clustering (D3)."""

    status: FieldCompareStatus
    hard_conflicts: tuple[str, ...] = ()
    reasons: tuple[str, ...] = ()
    actor_status: FieldCompareStatus = UNKNOWN
    action_status: FieldCompareStatus = UNKNOWN

    @property
    def is_conflict(self) -> bool:
        return self.status == CONFLICT


@lru_cache(maxsize=1)
def _action_map() -> dict[str, str]:
    path = Path(__file__).resolve().parents[3] / "configs" / "event_action_synonyms.yaml"
    if not path.exists():
        return {}
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: dict[str, str] = {}
    for canon, forms in raw.items():
        key = str(canon).upper()
        out[key.lower()] = key
        for form in forms or []:
            out[str(form).lower()] = key
    return out


def allowed_action_keys() -> list[str]:
    """Canonical ACTION_KEYs the analysis LLM may emit (from configs/event_action_synonyms.yaml)."""
    return sorted(set(_action_map().values()))


def allowed_actor_keys() -> list[str]:
    """Canonical ACTOR_KEYs the analysis LLM may emit (values of ACTOR_ALIASES)."""
    return sorted(set(ACTOR_ALIASES.values()))


def valid_actor_key(raw: Any) -> str | None:
    """Accept an LLM-supplied actor_key only if it is in the controlled vocabulary."""
    if not isinstance(raw, str):
        return None
    key = raw.strip().lower()
    return key if key in set(allowed_actor_keys()) else None


def valid_action_key(raw: Any) -> str | None:
    """Accept an LLM-supplied action_key only if it is in the controlled vocabulary."""
    if not isinstance(raw, str):
        return None
    key = raw.strip().upper()
    return key if key in set(allowed_action_keys()) else None


def tokenize(text: str | None) -> set[str]:
    if not text:
        return set()
    toks = re.findall(r"[a-z0-9\u4e00-\u9fff]+", text.lower())
    # Keep digit tokens of any length (instance IDs like "0"/"7") — length>1 only for words.
    return {t for t in toks if t not in STOPWORDS and (t.isdigit() or len(t) > 1)}


# Labels that mark distinct real-world instances when paired with a number.
_INSTANCE_LABEL_STEMS = {
    "batch": "batch",
    "batches": "batch",
    "round": "round",
    "rounds": "round",
    "measure": "measure",
    "measures": "measure",
    "case": "case",
    "cases": "case",
    "day": "day",
    "days": "day",
    "fill": "fill",
    "visit": "visit",
    "visits": "visit",
    "topic": "topic",
    "topics": "topic",
    "tool": "tool",
    "tools": "tool",
    "firm": "firm",
    "firms": "firm",
    "official": "official",
    "officials": "official",
    "import": "import",
    "imports": "import",
    "control": "control",
    "controls": "control",
    "chip": "chip",
    "chips": "chip",
    "semiconductor": "semiconductor",
    "semiconductors": "semiconductor",
    "affiliate": "affiliate",
    "affiliates": "affiliate",
    "bank": "bank",
    "banks": "bank",
}

_INSTANCE_LABELED_RE = re.compile(
    r"\b("
    + "|".join(sorted(_INSTANCE_LABEL_STEMS.keys(), key=len, reverse=True))
    + r")\s*[#:\-]?\s*(\d+)\b",
    re.IGNORECASE,
)
_INSTANCE_TRAILING_NUM_RE = re.compile(r"(?<![a-z0-9])(\d+)\s*$", re.IGNORECASE)


def extract_instance_markers(*texts: str | None) -> frozenset[str]:
    """Extract instance-discriminating markers (batch/round/measure/N, trailing IDs).

    Distinct markers imply distinct real-world events even when actor+action overlap.
    """
    markers: set[str] = set()
    for raw in texts:
        if not raw or not str(raw).strip():
            continue
        s = _strip_punct_ws(str(raw)).lower()
        for m in _INSTANCE_LABELED_RE.finditer(s):
            label = _INSTANCE_LABEL_STEMS.get(m.group(1).lower(), m.group(1).lower())
            markers.add(f"{label}:{m.group(2)}")
        # Trailing number as a generic instance id when no labeled marker captured it.
        tm = _INSTANCE_TRAILING_NUM_RE.search(s)
        if tm:
            markers.add(f"n:{tm.group(1)}")
    return frozenset(markers)


def _labeled_markers(markers: Iterable[str] | None) -> set[str]:
    """Markers with a semantic label (batch:19), excluding bare trailing n:19."""
    return {m for m in (markers or []) if not str(m).startswith("n:")}


def instance_markers_conflict(a: Iterable[str] | None, b: Iterable[str] | None) -> bool:
    """True when both sides carry instance markers that disagree.

    If both sides have *labeled* markers (batch/round/measure/…), those alone decide:
    sharing only a bare trailing ``n:N`` is not enough to treat them as the same instance
    (e.g. ``batch:15`` vs ``control:15`` must conflict).
    """
    sa, sb = set(a or []), set(b or [])
    if not sa or not sb:
        return False
    la, lb = _labeled_markers(sa), _labeled_markers(sb)
    if la and lb:
        return la.isdisjoint(lb)
    return sa.isdisjoint(sb)


def instance_markers_shared(a: Iterable[str] | None, b: Iterable[str] | None) -> set[str]:
    """Shared markers used for retrieval boost / score bonus (prefer labeled overlap)."""
    sa, sb = set(a or []), set(b or [])
    la, lb = _labeled_markers(sa), _labeled_markers(sb)
    if la and lb:
        return la & lb
    return sa & sb


def instance_markers_compatible(a: Iterable[str] | None, b: Iterable[str] | None) -> bool:
    """Compatible unless both sides have markers that fully disagree."""
    return not instance_markers_conflict(a, b)


def _strip_punct_ws(s: str) -> str:
    s = unicodedata.normalize("NFKC", s)
    s = re.sub(r"[^\w\s\u4e00-\u9fff\-./]", " ", s, flags=re.UNICODE)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _stem_token(tok: str) -> str:
    low = tok.lower()
    if low in _INFLECT_MAP:
        return _INFLECT_MAP[low]
    # conservative plural trim
    if len(low) > 4 and low.endswith("ies"):
        return low[:-3] + "y"
    if len(low) > 3 and low.endswith("s") and not low.endswith("ss"):
        return low[:-1]
    return low


def normalize_actor_text(raw: str | None) -> str | None:
    """Normalize actor surface text for matching. Unknown values keep normalized text."""
    if not raw or not str(raw).strip():
        return None
    s = _strip_punct_ws(str(raw)).lower()
    return s or None


def normalize_action_text(raw: str | None) -> str | None:
    """Normalize action phrase for matching (inflection-safe, fillers removed)."""
    if not raw or not str(raw).strip():
        return None
    s = _strip_punct_ws(str(raw)).lower()
    toks = [_stem_token(t) for t in re.findall(r"[a-z0-9\u4e00-\u9fff]+", s)]
    toks = [t for t in toks if t and t not in {"a", "an", "the", "to", "of", "on", "for"}]
    if not toks:
        return s or None
    return " ".join(toks)


def normalize_object_text(raw: str | None) -> str | None:
    """Normalize object/target text; preserves meaningful tokens in stable order."""
    if not raw or not str(raw).strip():
        return None
    s = _strip_punct_ws(str(raw)).lower()
    toks = sorted({_stem_token(t) for t in tokenize(s)})
    if not toks:
        return s[:128] if s else None
    return " ".join(toks)[:256]


def normalize_actor_key(raw: str | None) -> str | None:
    """Map surface form → canonical actor key. Unknown → None (text retained separately)."""
    if not raw:
        return None
    s = raw.strip().lower()
    if s in ACTOR_ALIASES:
        return ACTOR_ALIASES[s]
    for alias, key in sorted(ACTOR_ALIASES.items(), key=lambda kv: -len(kv[0])):
        if alias in s:
            return key
    return None


def normalize_action_key(raw: str | None) -> str | None:
    """Map surface form → canonical ACTION_KEY. Unknown → None.

    Avoid mapping an entire sentence to a key from an incidental verb when a stronger
    multiword action phrase is present (e.g. 'announces sanctions' → SANCTION not ANNOUNCE).
    Substring hits require token boundaries so 'invest' does not match 'investigating'.
    """
    if not raw:
        return None
    amap = _action_map()
    s = raw.strip().lower()
    if s in amap:
        return amap[s]
    # Prefer longer synonym forms first so multiword phrases win over incidental verbs.
    for form, canon in sorted(amap.items(), key=lambda kv: -len(kv[0])):
        if form == s or form in s.split():
            return canon
        # Multiword or CJK forms: allow bounded substring; ASCII stems need token edges.
        if len(form) >= 4:
            if re.search(r"[\u4e00-\u9fff]", form):
                if form in s:
                    return canon
            elif re.search(rf"(?<![a-z0-9]){re.escape(form)}(?![a-z0-9])", s):
                return canon
    for tok in tokenize(s):
        stemmed = _stem_token(tok)
        if stemmed in amap:
            return amap[stemmed]
        if tok in amap:
            return amap[tok]
    return None


def classify_action_key_gap(card: FingerprintCard) -> str | None:
    """Return a gap reason when ``card.action_key`` is missing, else None (D4).

    Reasons (deterministic, no lexicon growth):
    - ``empty_action_surface`` — no action / action_text and no usable llm key
    - ``invalid_llm_action_key`` — llm key present but outside controlled vocabulary
    - ``unmapped_action_surface`` — surface text present but synonym map misses it
    """
    if card.action_key:
        return None
    surface = (card.action or card.action_text or "").strip()
    raw_llm = card.llm_action_key
    if isinstance(raw_llm, str) and raw_llm.strip() and valid_action_key(raw_llm) is None:
        return "invalid_llm_action_key"
    if not surface:
        return "empty_action_surface"
    return "unmapped_action_surface"


def action_key_gap_summary(cards: Sequence[FingerprintCard]) -> dict[str, Any]:
    """Aggregate action-key gap counts by reason for eval reports (D4)."""
    counts: Counter[str] = Counter()
    examples: dict[str, list[dict[str, str | None]]] = defaultdict(list)
    for card in cards:
        reason = classify_action_key_gap(card)
        if not reason:
            continue
        counts[reason] += 1
        bucket = examples[reason]
        if len(bucket) < 8:
            bucket.append(
                {
                    "article_id": card.article_id,
                    "action": (card.action or "")[:120] or None,
                    "llm_action_key": card.llm_action_key,
                }
            )
    missing = sum(counts.values())
    return {
        "missing_action_key_count": missing,
        "by_reason": dict(counts),
        "examples_by_reason": dict(examples),
        "definition": (
            "Cards with null action_key, stratified by why normalization/vocabulary failed. "
            "Does not invent synonyms; measurement-only unless a directed D4 fix is applied."
        ),
    }


# Backward-compatible aliases used across the codebase / tests.
def normalize_actor(raw: str | None) -> str | None:
    return normalize_actor_key(raw)


def normalize_action(raw: str | None) -> str | None:
    return normalize_action_key(raw)


def normalize_object(raw: str | None) -> str | None:
    return normalize_object_text(raw)


def fingerprint_hash(
    actor_key: str | None,
    action_key: str | None,
    object_key: str | None,
    event_time: datetime | None = None,
    *,
    actor_text: str | None = None,
    action_text: str | None = None,
) -> str:
    """Stable hash for complete fingerprints.

    When canonical keys are missing, incorporate normalized text so incomplete/partial
    cards do not all collide on empty-key payloads.
    """
    day = ""
    if event_time:
        et = event_time if event_time.tzinfo else event_time.replace(tzinfo=timezone.utc)
        day = et.astimezone(timezone.utc).strftime("%Y-%m-%d")
    actor_part = actor_key or (f"t:{actor_text}" if actor_text else "")
    action_part = action_key or (f"t:{action_text}" if action_text else "")
    payload = f"{actor_part}|{action_part}|{object_key or ''}|{day}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:32]


def object_overlap(a: str | None, b: str | None) -> float:
    ta, tb = tokenize(a), tokenize(b)
    if not ta or not tb:
        if (a or "").strip() and (a or "").strip().lower() == (b or "").strip().lower():
            return 1.0
        return 0.0
    # Numeric tokens are instance-sensitive: conflicting digits tank overlap.
    nums_a = {t for t in ta if t.isdigit()}
    nums_b = {t for t in tb if t.isdigit()}
    if nums_a and nums_b and nums_a.isdisjoint(nums_b):
        return 0.15
    inter = len(ta & tb)
    union = len(ta | tb)
    base = inter / union if union else 0.0
    if nums_a and nums_b and nums_a == nums_b:
        base = min(1.0, base + 0.15)
    return base


def jaccard(a: Iterable[str] | None, b: Iterable[str] | None) -> float:
    sa, sb = set(a or []), set(b or [])
    if not sa or not sb:
        return 0.0
    return len(sa & sb) / len(sa | sb)


def rapidfuzz_ratio(a: str | None, b: str | None) -> float:
    """Token-sort similarity in [0, 1]. Falls back to Jaccard on tokens if RapidFuzz missing."""
    if not a or not b:
        return 0.0
    if _rf_fuzz is not None:
        return float(_rf_fuzz.token_sort_ratio(a, b)) / 100.0
    return jaccard(tokenize(a), tokenize(b))


def _tfidf_vectors(docs: Sequence[str]) -> list[dict[str, float]]:
    tokenized = [list(tokenize(d)) for d in docs]
    df: Counter[str] = Counter()
    for toks in tokenized:
        df.update(set(toks))
    n = max(len(docs), 1)
    vectors: list[dict[str, float]] = []
    for toks in tokenized:
        tf = Counter(toks)
        vec: dict[str, float] = {}
        length = max(sum(tf.values()), 1)
        for term, count in tf.items():
            idf = math.log((n + 1) / (df[term] + 1)) + 1.0
            vec[term] = (count / length) * idf
        vectors.append(vec)
    return vectors


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    if not a or not b:
        return 0.0
    keys = set(a) | set(b)
    dot = sum(a.get(k, 0.0) * b.get(k, 0.0) for k in keys)
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return dot / (na * nb)


def tfidf_cosine(a: str | None, b: str | None) -> float:
    """Pairwise TF-IDF cosine over a two-document corpus (lightweight, no sklearn)."""
    da, db = (a or "").strip(), (b or "").strip()
    if not da or not db:
        return 0.0
    va, vb = _tfidf_vectors([da, db])
    return _cosine(va, vb)


@dataclass
class MatchWeights:
    actor: float = 0.25
    action: float = 0.30
    object: float = 0.25
    time: float = 0.10
    summary: float = 0.10

    @classmethod
    def from_mapping(cls, raw: dict[str, float] | None) -> MatchWeights:
        if not raw:
            return cls()
        return cls(
            actor=float(raw.get("actor", cls.actor)),
            action=float(raw.get("action", cls.action)),
            object=float(raw.get("object", cls.object)),
            time=float(raw.get("time", cls.time)),
            summary=float(raw.get("summary", cls.summary)),
        )


@dataclass
class FingerprintCard:
    article_id: str
    actor: str | None = None
    action: str | None = None
    object: str | None = None
    target: str | None = None
    event_type: str | None = None
    location_label: str | None = None
    location_country_id: str | None = None
    qualifiers: dict[str, Any] = field(default_factory=dict)
    summary: str | None = None
    event_time: datetime | None = None
    published_at: datetime | None = None
    confidence: float = 0.5
    evidence: dict[str, Any] = field(default_factory=dict)
    analysis_id: str | None = None
    article_version_id: str | None = None
    # Standardized keys emitted by the analysis LLM (validated against the controlled vocabulary).
    # When present they take precedence over the alias/synonym dictionaries.
    llm_actor_key: str | None = None
    llm_action_key: str | None = None

    @property
    def actor_text(self) -> str | None:
        return normalize_actor_text(self.actor)

    @property
    def action_text(self) -> str | None:
        return normalize_action_text(self.action)

    @property
    def object_text(self) -> str | None:
        return normalize_object_text(self.object)

    @property
    def actor_key(self) -> str | None:
        return valid_actor_key(self.llm_actor_key) or normalize_actor_key(self.actor)

    @property
    def action_key(self) -> str | None:
        surface = normalize_action_key(self.action)
        llm = valid_action_key(self.llm_action_key)
        # Prefer strong lexical *verbs* when the LLM emitted a generic key
        # (e.g. surface "denies …" → DENY beating llm RESPOND). Do not let nouns
        # like "election" inside a reaction phrase override RESPOND → VOTE.
        if surface and llm and surface != llm and llm in {"RESPOND", "ANNOUNCE", "WARN", "ACCUSE"}:
            act = self.action or ""
            if surface == "DENY" and re.search(r"\bden(?:y|ies|ied|ying)\b", act, re.I):
                return surface
            if surface == "BUY" and re.search(
                r"\b(buy|buys|buying|bought|purchase|purchases|purchasing|purchased)\b",
                act,
                re.I,
            ):
                return surface
            if surface == "SIGN" and re.search(r"\bsign(?:s|ed|ing)?\b", act, re.I):
                return surface
        return llm or surface

    @property
    def object_key(self) -> str | None:
        return normalize_object_text(self.object)

    @property
    def event_relation(self) -> str:
        rel = (self.qualifiers or {}).get("event_relation") or self.evidence.get("event_relation")
        return str(rel or "new_event_candidate").strip().lower()

    @property
    def completeness(self) -> Completeness:
        """Graded validity — missing keys alone never force insufficient."""
        if self.event_relation == "background_reference":
            return "background"
        has_actor = bool(self.actor_key or self.actor_text)
        has_action = bool(self.action_key or self.action_text)
        has_context = bool(self.object_text or (self.summary and self.summary.strip()) or self.target)
        if has_actor and has_action and has_context:
            return "complete"
        if has_action and has_context:
            return "partial"
        if has_action and has_actor:
            return "partial"
        if has_action or (has_actor and has_context):
            return "partial"
        return "insufficient"

    @property
    def is_insufficient(self) -> bool:
        return self.completeness == "insufficient"

    @property
    def is_background(self) -> bool:
        return self.completeness == "background"

    @property
    def eligible_for_retrieval(self) -> bool:
        return self.completeness in {"complete", "partial"}

    @property
    def eligible_for_auto_merge(self) -> bool:
        """Only complete cards may auto-merge into SAME_EVENT clusters."""
        return self.completeness == "complete"

    @property
    def instance_markers(self) -> frozenset[str]:
        """Discriminators like batch:19 / round:2 / n:7 from object, target, summary."""
        return extract_instance_markers(self.object, self.target, self.summary, self.action)

    @property
    def match_time(self) -> tuple[datetime | None, str | None]:
        """Time used only for SAME_EVENT matching tolerance — never as Event.event_time.

        Returns (datetime, time_basis) where basis is event_time | published_at_fallback | None.
        """
        if self.event_time is not None:
            return self.event_time, "event_time"
        if self.published_at is not None:
            return self.published_at, "published_at_fallback"
        return None, None

    @property
    def effective_time(self) -> datetime | None:
        """Deprecated alias for match_time[0]. Do not persist as Event.event_time."""
        return self.match_time[0]

    def retrieval_tokens(self) -> set[str]:
        toks: set[str] = set()
        if self.actor_key:
            toks.add(f"ak:{self.actor_key}")
        if self.action_key:
            toks.add(f"ck:{self.action_key}")
        toks |= {f"at:{t}" for t in tokenize(self.actor_text)}
        toks |= {f"xt:{t}" for t in tokenize(self.action_text)}
        toks |= {f"ot:{t}" for t in tokenize(self.object_text)}
        toks |= {f"st:{t}" for t in tokenize(self.summary)}
        if self.target:
            toks |= {f"tg:{t}" for t in tokenize(self.target)}
        # Instance markers are first-class retrieval keys (batch:N, n:N, …).
        toks |= {f"im:{m}" for m in self.instance_markers}
        return toks

    def to_fingerprint_dict(self) -> dict[str, Any]:
        grade = self.completeness
        # Hash for complete cards only — partial/insufficient/background must not collide
        # into Event upserts via empty-key hashes.
        if grade == "complete":
            fp = fingerprint_hash(
                self.actor_key,
                self.action_key,
                self.object_key,
                self.event_time,
                actor_text=self.actor_text,
                action_text=self.action_text,
            )
            status = "ok"
        elif grade == "background":
            fp = None
            status = "BACKGROUND_REFERENCE"
        elif grade == "partial":
            fp = None
            status = "PARTIAL"
        else:
            fp = None
            status = "INSUFFICIENT_INFORMATION"
        return {
            "actor": self.actor,
            "action": self.action,
            "object": self.object,
            "target": self.target,
            "event_type": self.event_type,
            "location": {
                "label": self.location_label,
                "country_id": self.location_country_id,
            },
            "qualifiers": self.qualifiers,
            "summary": self.summary,
            "event_time": self.event_time.isoformat() if self.event_time else None,
            "published_at": self.published_at.isoformat() if self.published_at else None,
            "actor_key": self.actor_key,
            "action_key": self.action_key,
            "actor_text": self.actor_text,
            "action_text": self.action_text,
            "object_text": self.object_text,
            "llm_actor_key": valid_actor_key(self.llm_actor_key),
            "llm_action_key": valid_action_key(self.llm_action_key),
            "object_key": self.object_key,
            "completeness": grade,
            "status": status,
            "fingerprint_hash": fp,
        }


def _time_compatibility(a: FingerprintCard, b: FingerprintCard) -> tuple[float, str | None]:
    ta, basis_a = a.match_time
    tb, basis_b = b.match_time
    if not ta or not tb:
        return 0.5, None  # unknown time → neutral, not a hard fail
    t1 = ta if ta.tzinfo else ta.replace(tzinfo=timezone.utc)
    t2 = tb if tb.tzinfo else tb.replace(tzinfo=timezone.utc)
    delta = abs(t1 - t2)
    if delta > TIME_WINDOW:
        return 0.0, "outside_window"
    # Linear decay inside window
    score = 1.0 - (delta / TIME_WINDOW) * 0.5
    if basis_a == "published_at_fallback" or basis_b == "published_at_fallback":
        a.evidence.setdefault("time_basis", basis_a or "unknown")
        b.evidence.setdefault("time_basis", basis_b or "unknown")
    return score, None


def _actor_similarity(a: FingerprintCard, b: FingerprintCard) -> tuple[float, bool]:
    """Return (score, hard_conflict)."""
    if a.actor_key and b.actor_key:
        if a.actor_key == b.actor_key:
            return 1.0, False
        return 0.0, True
    sim = rapidfuzz_ratio(a.actor_text, b.actor_text)
    # Shared head token (e.g. "taiwan voters" / "taiwan residents") is not a hard conflict.
    toks_a = tokenize(a.actor_text)
    toks_b = tokenize(b.actor_text)
    shared_head = bool(toks_a & toks_b)
    if a.actor_text and b.actor_text and sim < 0.35 and not shared_head:
        # Distinct non-keyed actors with low text overlap → soft conflict
        return sim, True
    if shared_head and sim < 0.35:
        sim = max(sim, 0.4)
    return sim, False


# Soft-compatible action keys: same concrete instance often labeled differently
# across wires (referendum approve vs vote; deny mis-tagged as respond).
_SOFT_ACTION_KEY_PAIRS = frozenset(
    {
        frozenset({"VOTE", "APPROVE"}),
        frozenset({"DENY", "RESPOND"}),
    }
)
SOFT_ACTION_KEY_PAIRS = _SOFT_ACTION_KEY_PAIRS


def classify_field_compare(
    left: str | None,
    right: str | None,
    *,
    soft_pairs: bool = False,
    soft_pair_set: frozenset[frozenset[str]] | None = None,
) -> FieldCompareStatus:
    """Compare two identity field values. Missing either side is UNKNOWN, never CONFLICT."""
    if not left and not right:
        return UNKNOWN
    if not left or not right:
        return UNKNOWN
    if left == right:
        return MATCH
    if soft_pairs:
        pairs = soft_pair_set if soft_pair_set is not None else _SOFT_ACTION_KEY_PAIRS
        if frozenset({left, right}) in pairs:
            return WEAK_MATCH
    return CONFLICT


def action_keys_soft_compatible(a_key: str | None, b_key: str | None) -> bool:
    """True when action keys are equal or a trusted soft pair (VOTE↔APPROVE, DENY↔RESPOND)."""
    status = classify_field_compare(a_key, b_key, soft_pairs=True)
    return status in {MATCH, WEAK_MATCH}


def _object_token_overlap(a: FingerprintCard, b: FingerprintCard) -> float:
    toks_a = set((a.object_key or "").split())
    toks_b = set((b.object_key or "").split())
    return len(toks_a & toks_b) / max(len(toks_a | toks_b), 1)


def decide_identity(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    detail: dict[str, Any] | None = None,
) -> IdentityDecision:
    """One canonical MATCH/WEAK_MATCH/UNKNOWN/CONFLICT decision for pairwise + cluster.

    Soft-compatible action keys (VOTE↔APPROVE, DENY↔RESPOND) never re-veto as a raw
    action_key CONFLICT. Stage / instance / instrument markers remain hard blockers.
    Missing keys are UNKNOWN, never CONFLICT.
    """
    detail = detail or score_pair(a, b)
    raw_conflicts = detect_explicit_instance_conflicts(a, b, detail=detail)
    hard = [c for c in raw_conflicts if c in HARD_IDENTITY_CONFLICTS]
    reasons: list[str] = []

    actor_status = classify_field_compare(a.actor_key, b.actor_key)
    action_status = classify_field_compare(a.action_key, b.action_key, soft_pairs=True)
    overlap = _object_token_overlap(a, b)

    if instance_markers_conflict(a.instance_markers, b.instance_markers):
        if "different_instance_markers" not in hard:
            hard.append("different_instance_markers")

    # Soft action pairs: never treat as different_action hard conflict / raw-key veto.
    if action_status == WEAK_MATCH:
        reasons.append("soft_action_pair")
        hard = [c for c in hard if c != "different_action"]

    remaining = list(hard)
    if remaining:
        only_actor = remaining == ["different_actor"]
        only_action = remaining == ["different_action"]
        if only_actor and overlap >= 0.5:
            remaining = []
            reasons.append("actor_conflict_softened_by_object_overlap")
        elif only_action and overlap >= 0.6:
            remaining = []
            reasons.append("action_conflict_softened_by_object_overlap")
        elif not only_actor and not only_action:
            pass  # keep multi-conflict hard set
        elif only_actor and overlap < 0.5:
            pass
        elif only_action and overlap < 0.6:
            pass

    # Field-status path (no second raw action_key veto after soft/unknown accept).
    if not remaining:
        if actor_status == CONFLICT and overlap < 0.5:
            remaining = ["different_actor"]
        elif action_status == CONFLICT and overlap < 0.6:
            remaining = ["different_action"]
        # WEAK_MATCH / MATCH / UNKNOWN action → no raw-key veto.

    if remaining:
        return IdentityDecision(
            status=CONFLICT,
            hard_conflicts=tuple(remaining),
            reasons=tuple(reasons) or ("hard_identity_conflict",),
            actor_status=actor_status,
            action_status=action_status,
        )

    if actor_status == MATCH and action_status == MATCH:
        status: FieldCompareStatus = MATCH
        if not reasons:
            reasons.append("keys_match")
    elif action_status == WEAK_MATCH or actor_status == WEAK_MATCH:
        status = WEAK_MATCH
        if not reasons:
            reasons.append("soft_compatible_keys")
    elif actor_status == UNKNOWN or action_status == UNKNOWN:
        status = UNKNOWN
        if not reasons:
            reasons.append("missing_identity_fields")
    else:
        status = UNKNOWN
        if not reasons:
            reasons.append("no_hard_conflict")

    return IdentityDecision(
        status=status,
        hard_conflicts=(),
        reasons=tuple(reasons),
        actor_status=actor_status,
        action_status=action_status,
    )


def _action_similarity(a: FingerprintCard, b: FingerprintCard) -> tuple[float, bool]:
    if a.action_key and b.action_key:
        if a.action_key == b.action_key:
            return 1.0, False
        if frozenset({a.action_key, b.action_key}) in _SOFT_ACTION_KEY_PAIRS:
            return 0.72, False
        return 0.0, True
    # Canonical synonym map even when keys were not pre-populated on the card.
    ka, kb = normalize_action_key(a.action), normalize_action_key(b.action)
    if ka and kb and ka == kb:
        return 1.0, False
    if ka and kb and frozenset({ka, kb}) in _SOFT_ACTION_KEY_PAIRS:
        return 0.72, False
    # Blend RapidFuzz phrase similarity with TF-IDF over action text.
    rf = rapidfuzz_ratio(a.action_text, b.action_text)
    tf = tfidf_cosine(a.action_text, b.action_text)
    sim = 0.6 * rf + 0.4 * tf
    # Stem-level overlap (buy/buying vs purchase/purchasing after inflection + synonym key).
    stem_a = {_stem_token(t) for t in tokenize(a.action_text)}
    stem_b = {_stem_token(t) for t in tokenize(b.action_text)}
    if stem_a and stem_b and not stem_a.isdisjoint(stem_b):
        sim = max(sim, 0.55)
    if a.action_text and b.action_text and sim < 0.35:
        return sim, True
    return sim, False


# ---------------------------------------------------------------------------
# Step B — Action-level EventIdentity + positive-evidence SAME_EVENT
# ---------------------------------------------------------------------------

_GENERIC_OBJECT_TOKENS = frozenset(
    {
        "export",
        "exports",
        "import",
        "imports",
        "control",
        "controls",
        "restriction",
        "restrictions",
        "curb",
        "curbs",
        "sanction",
        "sanctions",
        "tariff",
        "tariffs",
        "measure",
        "measures",
        "policy",
        "policies",
        "rule",
        "rules",
        "announcement",
        "statement",
        "trade",
        "market",
        "entity",
        "list",
        "addition",
        "additions",
        "new",
        "advanced",
        "industrial",
        "official",
        "officials",
        "visit",
        "visits",
    }
)

_ACTION_STAGE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("propose", re.compile(r"\b(propos\w*|consider\w*|plan(?:s|ned|ning)?|draft\w*)\b", re.I)),
    (
        "announce",
        re.compile(
            r"\b(announc\w*|unveil\w*|declar\w*|introduc\w*|roll(?:ed|ing)?\s+out)\b",
            re.I,
        ),
    ),
    ("sign", re.compile(r"\b(sign(?:s|ed|ing)?|approv\w*)\b", re.I)),
    (
        "implement",
        re.compile(r"\b(implement\w*|enforc\w*|execut\w*|enter(?:s|ed)?\s+into\s+force)\b", re.I),
    ),
    ("revoke", re.compile(r"\b(revok\w*|lift\w*|eas(?:e|ed|ing)|repeal\w*|withdraw\w*)\b", re.I)),
]

_INSTRUMENT_RE = re.compile(
    r"\b("
    r"executive\s+order|eo|public\s+law|p\.?l\.?|h\.?\s*r\.?|s\.|"
    r"bill|act|regulation|directive|decree|notice|circular"
    r")\s*[#:]?\s*([A-Za-z0-9][\w\-./]*)",
    re.IGNORECASE,
)


@dataclass
class EventIdentity:
    """Match-time action-instance identity (no DB schema change)."""

    actor: str | None = None
    action: str | None = None
    object: str | None = None
    target: str | None = None
    event_time: datetime | None = None
    event_type: str | None = None
    location: str | None = None
    qualifiers: dict[str, Any] = field(default_factory=dict)
    instrument: str | None = None
    reference_ids: list[str] = field(default_factory=list)
    identity_evidence: list[str] = field(default_factory=list)
    completeness: str = "insufficient"
    action_stage: str | None = None
    instance_markers: frozenset[str] = field(default_factory=frozenset)

    def missing_identity_fields(self) -> list[str]:
        missing: list[str] = []
        if not (self.actor or "").strip():
            missing.append("actor")
        if not (self.action or "").strip():
            missing.append("action")
        if not (self.object or self.target or "").strip():
            missing.append("object")
        if self.event_time is None:
            missing.append("event_time")
        if not self.instrument and not self.reference_ids:
            missing.append("instrument")
            missing.append("reference_ids")
        return missing


def infer_action_stage(action: str | None, summary: str | None = None) -> str | None:
    """Coarse action-stage label for conflict checks (propose/announce/sign/implement/revoke)."""
    blob = f"{action or ''} {summary or ''}".strip()
    if not blob:
        return None
    for stage, pat in _ACTION_STAGE_PATTERNS:
        if pat.search(blob):
            return stage
    return None


def _normalize_ref_token(raw: str) -> str:
    s = _strip_punct_ws(raw).lower()
    s = re.sub(r"\s+", " ", s).strip()
    return s


def extract_instruments_and_refs(
    *,
    instrument: str | None = None,
    reference_ids: Sequence[str] | None = None,
    evidence: dict[str, Any] | None = None,
    qualifiers: dict[str, Any] | None = None,
    texts: Sequence[str | None] = (),
) -> tuple[str | None, list[str]]:
    """Collect instrument / reference anchors from explicit fields and light text patterns."""
    refs: list[str] = []
    inst = (instrument or "").strip() or None
    ev = evidence or {}
    qu = qualifiers or {}

    for key in ("instrument", "policy_instrument", "official_instrument"):
        val = ev.get(key) or qu.get(key)
        if isinstance(val, str) and val.strip():
            inst = inst or val.strip()
            refs.append(_normalize_ref_token(val))

    raw_refs = reference_ids or ev.get("reference_ids") or qu.get("reference_ids") or []
    if isinstance(raw_refs, str):
        raw_refs = [raw_refs]
    for r in list(raw_refs) + list(ev.get("event_evidence_refs") or []):
        if isinstance(r, str) and r.strip():
            refs.append(_normalize_ref_token(r))

    for raw in texts:
        if not raw:
            continue
        for m in _INSTRUMENT_RE.finditer(str(raw)):
            label = _normalize_ref_token(m.group(0))
            refs.append(label)
            if not inst:
                inst = m.group(0).strip()

    # Dedup preserving order.
    seen: set[str] = set()
    uniq: list[str] = []
    for r in refs:
        if r and r not in seen:
            seen.add(r)
            uniq.append(r)
    return inst, uniq


def build_event_identity(card: FingerprintCard) -> EventIdentity:
    """Derive match-time EventIdentity from an existing FingerprintCard."""
    inst, refs = extract_instruments_and_refs(
        instrument=(card.qualifiers or {}).get("instrument")
        if isinstance(card.qualifiers, dict)
        else None,
        evidence=card.evidence if isinstance(card.evidence, dict) else None,
        qualifiers=card.qualifiers if isinstance(card.qualifiers, dict) else None,
        texts=(card.object, card.target, card.summary, card.action),
    )
    markers = card.instance_markers
    evidence_tags: list[str] = []
    if markers:
        evidence_tags.append("instance_markers")
    if inst or refs:
        evidence_tags.append("instrument_or_reference")
    if card.event_time is not None:
        evidence_tags.append("event_time")
    if card.object_text or card.target:
        evidence_tags.append("object_or_target")
    return EventIdentity(
        actor=card.actor_text or card.actor,
        action=card.action_text or card.action,
        object=card.object_text or card.object,
        target=normalize_object_text(card.target) if card.target else card.target,
        event_time=card.event_time,
        event_type=card.event_type,
        location=card.location_label,
        qualifiers=dict(card.qualifiers or {}),
        instrument=inst,
        reference_ids=refs,
        identity_evidence=evidence_tags,
        completeness=card.completeness,
        action_stage=infer_action_stage(card.action, card.summary),
        instance_markers=markers,
    )


def _specific_object_tokens(*texts: str | None) -> set[str]:
    toks: set[str] = set()
    for t in texts:
        for tok in tokenize(t):
            if tok.isdigit() or tok in _GENERIC_OBJECT_TOKENS:
                continue
            toks.add(tok)
    return toks


_HARD_NEWS_OUTCOME_RE = re.compile(
    r"(elect(?:ion|ions|ed)?|vote[sd]?|voting|referendum|ballot|polls?|"
    r"mayor(?:al)?|concede[sd]?|wahl(?:en)?|选举|选战|公投|投票|举行)",
    re.IGNORECASE,
)
_HARD_NEWS_REFERENDUM_RE = re.compile(
    r"(referendum|nuclear|公投|核武|核电|核能|核四|核\-free|nuclear\-free)",
    re.IGNORECASE,
)
_HARD_NEWS_LOCAL_ELECTION_RE = re.compile(
    r"(mayor(?:al)?|local\s+elect(?:ion|ions)|local\s+poll|kommunal|kommunalwahlen|"
    r"votes?\s+in\s+elections?|九合一|地方选举|地方選舉|县市长|縣市長|\bdpp\b|\bkmt\b|"
    r"taipei\s+race|ruling\s+party|opposition\s+retains)",
    re.IGNORECASE,
)

# vote_generic may align with local_election (election-night packages) but never with referendum.
_HARD_NEWS_COMPATIBLE_FAMILIES = frozenset(
    {
        frozenset({"local_election", "local_election"}),
        frozenset({"referendum", "referendum"}),
        frozenset({"vote_generic", "vote_generic"}),
        frozenset({"local_election", "vote_generic"}),
    }
)

# Minimal cross-language place/outcome cues for hard-news token overlap.
_HARD_NEWS_TOKEN_NORM = {
    "taipeh": "taipei",
    "taibei": "taipei",
    "台北": "taipei",
    "北市": "taipei",
    "wahlen": "election",
    "wahl": "election",
    "kommunalwahlen": "election",
    "选举": "election",
    "選舉": "election",
    "公投": "referendum",
    "选战": "election",
}


def _hard_news_norm_tokens(texts: list[str | None]) -> set[str]:
    out: set[str] = set()
    for text in texts:
        for tok in tokenize(text):
            out.add(_HARD_NEWS_TOKEN_NORM.get(tok, tok))
        # Also map CJK unigrams present in the raw string for titles without spaces.
        if text:
            for cue, norm in _HARD_NEWS_TOKEN_NORM.items():
                if cue in text:
                    out.add(norm)
    return out


def _card_title(card: FingerprintCard) -> str | None:
    ev = card.evidence or {}
    t = ev.get("title")
    if isinstance(t, str) and t.strip():
        return t.strip()
    return None


def _identity_blob(card: FingerprintCard) -> str:
    parts = [
        _card_title(card),
        card.actor,
        card.action,
        card.object,
        card.target,
        card.summary,
    ]
    return " ".join(p for p in parts if p)


def surface_near_duplicate(a: FingerprintCard, b: FingerprintCard) -> bool:
    """Syndication / near-duplicate surfaces (title, summary, or identity blob)."""
    ta, tb = _card_title(a), _card_title(b)
    if ta and tb and rapidfuzz_ratio(ta, tb) >= NEAR_DUP_TITLE_THRESHOLD:
        return True
    if a.summary and b.summary and rapidfuzz_ratio(a.summary, b.summary) >= NEAR_DUP_SUMMARY_THRESHOLD:
        return True
    if rapidfuzz_ratio(_identity_blob(a), _identity_blob(b)) >= NEAR_DUP_BLOB_THRESHOLD:
        return True
    return False


def _hard_news_family(blob: str) -> str | None:
    """Coarse hard-news family so local elections do not glue onto nuclear referenda."""
    if not blob or not _HARD_NEWS_OUTCOME_RE.search(blob):
        return None
    if _HARD_NEWS_REFERENDUM_RE.search(blob):
        return "referendum"
    if _HARD_NEWS_LOCAL_ELECTION_RE.search(blob):
        return "local_election"
    return "vote_generic"


def _hard_news_shared_outcome(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    detail: dict[str, Any],
) -> bool:
    """Retain hard-news election/referendum/vote clusters without marker-less topic merges.

    Requires an outcome cue on action or title (not summary alone) so reaction/statement
    pieces that merely mention an election do not glue onto the results cluster.
    Local-election and referendum families do not cross-merge.
    """
    action_title_a = f"{a.action or ''} {_card_title(a) or ''}"
    action_title_b = f"{b.action or ''} {_card_title(b) or ''}"
    fam_a = _hard_news_family(action_title_a)
    fam_b = _hard_news_family(action_title_b)
    if not fam_a or not fam_b:
        return False
    if frozenset({fam_a, fam_b}) not in _HARD_NEWS_COMPATIBLE_FAMILIES:
        return False
    if detail.get("instance_conflict"):
        return False
    # Drop ultra-generic geography/process tokens from the shared-token bar.
    generic_shared = {
        "taiwan",
        "local",
        "party",
        "result",
        "results",
        "vote",
        "votes",
        "voter",
        "voters",
        "election",
        "elections",
        "poll",
        "polls",
    }
    ta, tb = _card_title(a), _card_title(b)
    spec_a = _hard_news_norm_tokens([a.summary, a.object, a.target, ta])
    spec_b = _hard_news_norm_tokens([b.summary, b.object, b.target, tb])
    # Keep only somewhat-specific cues (drop generic process/geo).
    shared = (spec_a & spec_b) - generic_shared
    if len(shared) >= 2:
        return True
    if len(shared) >= 1 and float(detail.get("summary") or 0.0) >= 0.35:
        return True
    # Same family + strong title token overlap (multi-language may share few Latin tokens).
    if ta and tb and len((_hard_news_norm_tokens([ta]) & _hard_news_norm_tokens([tb])) - generic_shared) >= 2:
        return True
    if float(detail.get("action") or 0.0) < 0.7:
        return False
    # Exact specific family (local_election↔local_election / referendum↔referendum)
    # tolerates multi-language object fragmentation without shared Latin tokens.
    if fam_a == fam_b and fam_a in {"local_election", "referendum"}:
        return True
    # vote_generic bridges only when a non-generic cue is shared (blocks thematic
    # "elections offer freedoms" features from gluing onto results packages).
    if frozenset({fam_a, fam_b}) == frozenset({"local_election", "vote_generic"}):
        return len(shared) >= 1
    return False


_REUNIFICATION_RE = re.compile(r"(reunif|re\-unif|统一|統一)", re.IGNORECASE)


def _is_reunification_statement(card: FingerprintCard) -> bool:
    blob = f"{card.action or ''} {_card_title(card) or ''} {card.object or ''} {card.summary or ''}"
    return bool(_REUNIFICATION_RE.search(blob))


def _is_election_outcome_focus(card: FingerprintCard) -> bool:
    """Primary election/referendum outcome — not a reunification reaction that mentions polls."""
    if _is_reunification_statement(card):
        return False
    fam = _hard_news_family(f"{card.action or ''} {_card_title(card) or ''}")
    return fam in {"local_election", "referendum", "vote_generic"}


def detect_explicit_instance_conflicts(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    detail: dict[str, Any] | None = None,
    id_a: EventIdentity | None = None,
    id_b: EventIdentity | None = None,
) -> list[str]:
    """Hard identity conflicts. Missing fields are never treated as conflicts."""
    detail = detail or score_pair(a, b)
    id_a = id_a or build_event_identity(a)
    id_b = id_b or build_event_identity(b)
    conflicts: list[str] = []
    near = surface_near_duplicate(a, b)
    hard_news = _hard_news_shared_outcome(a, b, detail=detail)
    soft_surface = near or hard_news

    if detail.get("instance_conflict"):
        conflicts.append("different_instance_markers")
    # Election results vs reunification reaction — related topic, distinct action instances.
    if (_is_reunification_statement(a) and _is_election_outcome_focus(b)) or (
        _is_reunification_statement(b) and _is_election_outcome_focus(a)
    ):
        conflicts.append("election_vs_reunification_statement")
    # Near-duplicate / hard-news clusters: fragmented actor/action surfaces are not hard conflicts.
    if detail.get("actor_conflict") and not soft_surface:
        conflicts.append("different_actor")
    if detail.get("action_conflict") and not soft_surface:
        conflicts.append("different_action")
    if detail.get("target_conflict"):
        conflicts.append("different_target")

    # Distinct instruments / official references when both sides have them.
    refs_a, refs_b = set(id_a.reference_ids), set(id_b.reference_ids)
    if id_a.instrument and id_b.instrument:
        if _normalize_ref_token(id_a.instrument) != _normalize_ref_token(id_b.instrument):
            conflicts.append("different_policy_instrument")
    elif refs_a and refs_b and refs_a.isdisjoint(refs_b):
        # Only when both have refs and none overlap.
        conflicts.append("different_official_reference")

    # Action-stage conflict (e.g. propose vs implement) when both detected and disagree.
    if id_a.action_stage and id_b.action_stage and id_a.action_stage != id_b.action_stage:
        conflicts.append("different_action_stage")

    # True event_time conflict (never published_at): both present and outside window.
    if a.event_time is not None and b.event_time is not None and detail.get("time_note") == "outside_window":
        conflicts.append("different_event_time")

    # Distinct concrete objects with only weak overlap (when both sides have specific tokens).
    # Skip when near-dup syndication, hard-news shared outcome, or strongly aligned action+actor
    # (object fields often split differently across syndication / multi-language coverage).
    spec_a = _specific_object_tokens(a.object, a.target)
    spec_b = _specific_object_tokens(b.object, b.target)
    action_s = float(detail.get("action") or 0.0)
    actor_aligned = bool(
        (a.actor_key and b.actor_key and a.actor_key == b.actor_key)
        or float(detail.get("actor") or 0.0) >= 0.4
    )
    if (
        spec_a
        and spec_b
        and spec_a.isdisjoint(spec_b)
        and float(detail.get("object") or 0.0) < 0.35
        and not detail.get("instance_match")
        and not near
        and not hard_news
        and not (action_s >= 0.7 and actor_aligned)
    ):
        conflicts.append("different_object_instance")

    # Dedup preserve order.
    out: list[str] = []
    seen: set[str] = set()
    for c in conflicts:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def has_positive_same_action_instance_evidence(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    detail: dict[str, Any] | None = None,
    id_a: EventIdentity | None = None,
    id_b: EventIdentity | None = None,
) -> tuple[bool, list[str]]:
    """Positive identity anchors required for automatic SAME_EVENT.

    Retrieval/similarity scores alone are never sufficient.
    """
    detail = detail or score_pair(a, b)
    id_a = id_a or build_event_identity(a)
    id_b = id_b or build_event_identity(b)
    evidence: list[str] = []
    near = surface_near_duplicate(a, b)
    hard_news = _hard_news_shared_outcome(a, b, detail=detail)

    # Soft actor/action conflicts are tolerated for near-dup syndication and hard-news
    # outcome clusters; labeled instance / stage conflicts still block below.
    soft_conflict = bool(detail.get("actor_conflict") or detail.get("action_conflict"))
    if soft_conflict and not near and not hard_news:
        return False, evidence
    # Distinct action stages are different concrete actions even with similar objects.
    if id_a.action_stage and id_b.action_stage and id_a.action_stage != id_b.action_stage:
        return False, evidence
    if detail.get("instance_conflict"):
        return False, evidence

    shared = instance_markers_shared(a.instance_markers, b.instance_markers)
    labeled_shared = {m for m in shared if not str(m).startswith("n:")}
    if labeled_shared:
        evidence.append("shared_instance_marker")

    refs_a, refs_b = set(id_a.reference_ids), set(id_b.reference_ids)
    shared_refs = refs_a & refs_b
    if shared_refs:
        evidence.append("same_official_reference")
    elif (
        id_a.instrument
        and id_b.instrument
        and _normalize_ref_token(id_a.instrument) == _normalize_ref_token(id_b.instrument)
    ):
        evidence.append("same_policy_instrument")

    bare_shared = {m for m in shared if str(m).startswith("n:")}
    if bare_shared and float(detail.get("object") or 0.0) >= 0.55:
        evidence.append("shared_numeric_instance")

    # Concrete aligned object/target identity (marker-less paraphrase path).
    spec_a = _specific_object_tokens(a.object, a.target)
    spec_b = _specific_object_tokens(b.object, b.target)
    obj_s = float(detail.get("object") or 0.0)
    action_s = float(detail.get("action") or 0.0)
    obj_rf = rapidfuzz_ratio(
        " ".join(x for x in [a.object_text, normalize_object_text(a.target)] if x),
        " ".join(x for x in [b.object_text, normalize_object_text(b.target)] if x),
    )
    concrete_ok = bool(spec_a) and bool(spec_b) and (
        not spec_a.isdisjoint(spec_b) or obj_s >= 0.7 or obj_rf >= 0.8
    )
    # Near-identical objects can tolerate softer action paraphrase (no hard action conflict).
    action_ok = action_s >= 0.45 or (obj_s >= 0.85 and action_s >= 0.30)
    if (
        concrete_ok
        and obj_s >= 0.35
        and action_ok
        and not detail.get("target_conflict")
        and not detail.get("instance_conflict")
    ):
        evidence.append("same_concrete_object_identity")

    # Same true event_time day + concrete object strengthens instance claim.
    if (
        a.event_time is not None
        and b.event_time is not None
        and detail.get("time_note") != "outside_window"
        and obj_s >= 0.55
        and concrete_ok
    ):
        evidence.append("aligned_event_time_and_object")

    # Near-duplicate syndication (identical/near titles or identity blobs).
    if near and not detail.get("instance_conflict"):
        evidence.append("near_duplicate_syndication")

    # Hard-news election/referendum/vote outcome cluster retention.
    if hard_news:
        evidence.append("shared_hard_news_outcome")

    # Named multilateral meeting: shared leader tokens + MEET family.
    if _shared_named_meeting(a, b, detail=detail):
        evidence.append("shared_named_meeting")

    # Same strong action key + soft-aligned actors + title/object overlap
    # (covers deny/deny paraphrase where object tokens are too generic alone).
    if (
        a.action_key
        and a.action_key == b.action_key
        and a.action_key in {"DENY", "BUY", "SIGN", "MEET", "VOTE", "APPROVE"}
        and action_s >= 0.7
        and (
            (a.actor_key and b.actor_key and a.actor_key == b.actor_key)
            or float(detail.get("actor") or 0.0) >= 0.35
            or bool(tokenize(a.actor_text) & tokenize(b.actor_text))
        )
        and (
            obj_s >= 0.5
            or len(tokenize(_card_title(a) or "") & tokenize(_card_title(b) or "")) >= 4
        )
        and not detail.get("instance_conflict")
    ):
        evidence.append("shared_action_key_instance")

    return bool(evidence), evidence


_LEADER_NAME_TOKENS = frozenset(
    {
        "putin",
        "trump",
        "xi",
        "jinping",
        "zelensky",
        "zelenskyy",
        "modi",
        "macron",
        "scholz",
    }
)
_MEETING_CUES = re.compile(
    r"(summit|trilateral|meeting|talks|会晤|峰会|会见)",
    re.IGNORECASE,
)
# Title-level arrival/greeting cues. Co-extracted MEET facets inherit the article
# title via evidence.title; without a title lock they SAME_EVENT summit packages
# via shared_named_meeting even when object overlap is 0.
_ARRIVAL_GREETING_TITLE = re.compile(
    r"\b(airport|tarmac|greet(?:s|ed|ing)?|hug(?:s|ged|ging)?|"
    r"embrace[ds]?|welcomed?\b.*\b(?:at|on)\b)",
    re.IGNORECASE,
)


def _greeting_title_blocks_named_meeting(card: FingerprintCard) -> bool:
    """True when the article title is an arrival/greeting instance, not a meeting.

    Titles that also carry meeting/summit/talks cues (e.g. greet-at-airport-for-summit)
    are allowed through so genuine airport-summit coverage can still link.
    """
    title = _card_title(card)
    if not title:
        return False
    if not _ARRIVAL_GREETING_TITLE.search(title):
        return False
    return not bool(_MEETING_CUES.search(title))


def _shared_named_meeting(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    detail: dict[str, Any],
) -> bool:
    """Retain week-wrap vs assessment coverage of the same named leaders' meeting."""
    keys = {k for k in (a.action_key, b.action_key) if k}
    if keys and keys != {"MEET"} and "MEET" not in keys:
        act_blob = f"{a.action or ''} {b.action or ''}"
        if not _MEETING_CUES.search(act_blob):
            return False
    # Title instance lock: refuse when either headline is airport/greeting-only.
    # Fixes multi-facet co-extraction where a secondary MEET card on a greeting
    # article inherits that title and falsely merges into summit packages.
    if _greeting_title_blocks_named_meeting(a) or _greeting_title_blocks_named_meeting(b):
        return False
    blob_a = _identity_blob(a).lower()
    blob_b = _identity_blob(b).lower()
    if not _MEETING_CUES.search(blob_a) or not _MEETING_CUES.search(blob_b):
        return False
    leaders_a = {t for t in tokenize(blob_a) if t in _LEADER_NAME_TOKENS}
    leaders_b = {t for t in tokenize(blob_b) if t in _LEADER_NAME_TOKENS}
    shared_leaders = leaders_a & leaders_b
    if len(shared_leaders) < 2:
        return False
    # Avoid gluing airport greetings onto summit packages: require a strong
    # summit/trilateral cue on both sides, or three shared leader names.
    strong = re.compile(r"(summit|trilateral|峰会)", re.IGNORECASE)
    if not (strong.search(blob_a) and strong.search(blob_b)) and len(shared_leaders) < 3:
        return False
    if detail.get("instance_conflict"):
        return False
    if float(detail.get("action") or 0.0) < 0.55:
        return False
    return True


def score_pair(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    weights: MatchWeights | dict[str, float] | None = None,
) -> dict[str, Any]:
    """Deterministic multi-signal score. Missing keys never auto-force UNRELATED/INSUFFICIENT/SAME."""
    w = weights if isinstance(weights, MatchWeights) else MatchWeights.from_mapping(weights)
    actor_s, actor_conflict = _actor_similarity(a, b)
    action_s, action_conflict = _action_similarity(a, b)
    obj_s = object_overlap(
        " ".join(x for x in [a.object_text, normalize_object_text(a.target)] if x),
        " ".join(x for x in [b.object_text, normalize_object_text(b.target)] if x),
    )
    time_s, time_note = _time_compatibility(a, b)
    summary_s = tfidf_cosine(a.summary, b.summary)
    # Target/scope penalty when explicit targets diverge (even if object tokens overlap).
    target_penalty = 0.0
    target_conflict = False
    if a.target and b.target:
        t_ov = object_overlap(a.target, b.target)
        t_rf = rapidfuzz_ratio(normalize_object_text(a.target), normalize_object_text(b.target))
        if t_ov < 0.35 and t_rf < 0.45:
            target_conflict = True
            target_penalty = 0.22 if obj_s >= 0.4 else 0.14

    inst_a, inst_b = a.instance_markers, b.instance_markers
    instance_conflict = instance_markers_conflict(inst_a, inst_b)
    instance_match = bool(instance_markers_shared(inst_a, inst_b))

    raw = (
        w.actor * actor_s
        + w.action * action_s
        + w.object * obj_s
        + w.time * time_s
        + w.summary * summary_s
    )
    # Soften surface conflicts for near-dup / hard-news so score is not crushed before
    # positive-evidence SAME_EVENT paths can fire.
    soft_detail = {
        "score": 0.0,
        "actor": actor_s,
        "action": action_s,
        "object": obj_s,
        "time": time_s,
        "summary": summary_s,
        "actor_conflict": actor_conflict,
        "action_conflict": action_conflict,
        "target_conflict": target_conflict,
        "instance_conflict": instance_conflict,
        "instance_match": instance_match,
        "time_note": time_note,
        "target_penalty": target_penalty,
    }
    soft_surface = surface_near_duplicate(a, b) or _hard_news_shared_outcome(
        a, b, detail=soft_detail
    )
    if actor_conflict and not soft_surface:
        raw -= 0.35
    if action_conflict and not soft_surface:
        raw -= 0.30
    raw -= target_penalty
    if instance_conflict:
        raw -= 0.45
    elif instance_match:
        raw += 0.08
    score = max(0.0, min(1.0, raw))
    soft_detail["score"] = score
    return soft_detail


def explain_relation(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    weights: MatchWeights | dict[str, float] | None = None,
    candidate_retrieval_reasons: list[str] | None = None,
) -> dict[str, Any]:
    """Full identity-aware pairwise decision with diagnostics (Step B/D).

    Retrieval similarity is recorded separately and never alone triggers SAME_EVENT.
    """
    if a.is_insufficient or b.is_insufficient:
        return {
            "decision": "INSUFFICIENT",
            "confidence": 0.1,
            "positive_evidence": [],
            "conflicts": [],
            "missing_identity_fields": sorted(
                set(build_event_identity(a).missing_identity_fields())
                | set(build_event_identity(b).missing_identity_fields())
            ),
            "decision_basis": "insufficient_card_completeness",
            "candidate_retrieval_reasons": list(candidate_retrieval_reasons or []),
            "score_components": {},
        }
    if a.is_background or b.is_background:
        return {
            "decision": "UNRELATED",
            "confidence": 0.05,
            "positive_evidence": [],
            "conflicts": ["background_reference"],
            "missing_identity_fields": [],
            "decision_basis": "background_reference",
            "candidate_retrieval_reasons": list(candidate_retrieval_reasons or []),
            "score_components": {},
        }

    detail = score_pair(a, b, weights=weights)
    score = float(detail["score"])
    id_a = build_event_identity(a)
    id_b = build_event_identity(b)
    conflicts = detect_explicit_instance_conflicts(a, b, detail=detail, id_a=id_a, id_b=id_b)
    identity = decide_identity(a, b, detail=detail)
    missing = sorted(set(id_a.missing_identity_fields()) | set(id_b.missing_identity_fields()))
    positive_ok, positive = has_positive_same_action_instance_evidence(
        a, b, detail=detail, id_a=id_a, id_b=id_b
    )

    decision: Relation
    basis: str

    # Canonical identity CONFLICT blocks SAME_EVENT (cluster + pairwise share this gate).
    if identity.status == CONFLICT and not (
        set(identity.hard_conflicts) <= {"different_actor", "different_action"}
        and positive_ok
    ):
        # Fall through to nuanced relation labels below using conflict list;
        # ensure hard identity conflicts are visible on the conflict list.
        for hc in identity.hard_conflicts:
            if hc not in conflicts:
                conflicts.append(hc)

    # 1) Hard conflicts first.
    if "different_instance_markers" in conflicts:
        decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "distinct_instance_markers"
        score = min(score, 0.4)
    elif "election_vs_reunification_statement" in conflicts:
        decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "election_vs_reunification_statement"
        score = min(score, 0.35)
    elif "different_action_stage" in conflicts:
        decision, basis = "RELATED_SUB_EVENT", "independent_action_stages"
        score = min(score, 0.65)
    elif "different_policy_instrument" in conflicts or "different_official_reference" in conflicts:
        decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "distinct_action_instruments"
        score = min(score, 0.45)
    elif "different_event_time" in conflicts and float(detail.get("object") or 0) < 0.7:
        decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "distinct_event_time"
        score = min(score, 0.35)
    elif "different_actor" in conflicts:
        if float(detail.get("object") or 0) >= 0.4:
            decision, basis = "RELATED_SUB_EVENT", "different_actor_related_object"
        else:
            decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "different_actor"
            score = max(0.2, min(score, 0.4))
    elif "different_action" in conflicts and float(detail.get("object") or 0) < 0.55:
        decision, basis = "UNRELATED", "different_action"
        score = max(0.1, min(score, 0.35))
    elif "different_target" in conflicts or "different_object_instance" in conflicts:
        if score >= 0.45:
            decision, basis = "RELATED_SUB_EVENT", "different_target_or_object"
            score = min(score, 0.65)
        else:
            decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "different_target_or_object"
    elif conflicts:
        decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "explicit_instance_conflict"
        score = min(score, 0.45)
    # 2) Positive identity evidence required for SAME_EVENT.
    elif (
        positive_ok
        and not detail.get("target_conflict")
        and not detail.get("instance_conflict")
        and (
            (
                score >= SAME_THRESHOLD
                and not detail.get("actor_conflict")
                and not detail.get("action_conflict")
            )
            or (
                # Near-dup syndication: slightly lower bar with fragmented surfaces.
                score >= NEAR_DUP_SAME_THRESHOLD
                and bool(
                    set(positive)
                    & {
                        "near_duplicate_syndication",
                        "shared_instance_marker",
                        "shared_action_key_instance",
                    }
                )
            )
            or (
                score >= NAMED_MEETING_SAME_THRESHOLD
                and "shared_named_meeting" in positive
            )
            or (
                # Hard-news election/referendum clusters (often cross-language).
                # Floor near-miss scores when action is strongly aligned.
                (
                    score >= HARD_NEWS_SAME_THRESHOLD
                    or (
                        float(detail.get("action") or 0.0) >= 0.7
                        and score >= HARD_NEWS_SAME_THRESHOLD - 0.02
                    )
                )
                and "shared_hard_news_outcome" in positive
            )
        )
    ):
        decision, basis = "SAME_EVENT", "positive_action_instance_evidence"
        if "shared_hard_news_outcome" in positive:
            score = max(score, HARD_NEWS_SAME_THRESHOLD)
    # 3) Thin / incomplete identity → unresolved rather than guess-merge.
    elif score >= AMBIGUOUS_LOW and not positive_ok:
        decision, basis = "INSUFFICIENT", "no_positive_instance_identity_evidence"
    elif detail["action"] < 0.45 and detail["object"] < 0.35:
        if detail["summary"] >= 0.4:
            decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "topic_only_similarity"
        else:
            decision, basis = "UNRELATED", "weak_action_object"
    elif detail["object"] < 0.35 and detail["summary"] < 0.45 and not detail.get("instance_match"):
        if score >= 0.4:
            decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "weak_object_without_instance"
            score = min(score, 0.55)
        else:
            decision, basis = "UNRELATED", "weak_object_without_instance"
    elif AMBIGUOUS_LOW <= score < AMBIGUOUS_HIGH:
        decision, basis = "INSUFFICIENT", "ambiguous_score_band"
    elif detail["object"] >= 0.25 and score >= 0.4:
        decision, basis = "RELATED_SUB_EVENT", "related_without_same_instance_proof"
    elif score >= 0.3:
        decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "topic_similarity_fallback"
    else:
        decision, basis = "UNRELATED", "low_score"

    # Final SAME_EVENT must not contradict canonical identity CONFLICT on hard blockers.
    if decision == "SAME_EVENT" and identity.status == CONFLICT:
        hard_blockers = [
            c
            for c in identity.hard_conflicts
            if c
            not in {
                "different_actor",
                "different_action",
            }
        ]
        if hard_blockers:
            decision, basis = "SAME_TOPIC_DIFFERENT_EVENT", "canonical_identity_conflict"
            score = min(score, 0.45)

    return {
        "decision": decision,
        "confidence": round(score, 6),
        "positive_evidence": positive,
        "conflicts": conflicts,
        "missing_identity_fields": missing,
        "decision_basis": basis,
        "identity_status": identity.status,
        "identity_hard_conflicts": list(identity.hard_conflicts),
        "identity_reasons": list(identity.reasons),
        "candidate_retrieval_reasons": list(candidate_retrieval_reasons or []),
        "score_components": {
            "score": score,
            "actor": detail.get("actor"),
            "action": detail.get("action"),
            "object": detail.get("object"),
            "time": detail.get("time"),
            "summary": detail.get("summary"),
            "time_note": detail.get("time_note"),
            "instance_match": detail.get("instance_match"),
            "instance_conflict": detail.get("instance_conflict"),
        },
        "identities": {
            "a": {
                "instrument": id_a.instrument,
                "reference_ids": id_a.reference_ids,
                "action_stage": id_a.action_stage,
                "markers": sorted(id_a.instance_markers),
            },
            "b": {
                "instrument": id_b.instrument,
                "reference_ids": id_b.reference_ids,
                "action_stage": id_b.action_stage,
                "markers": sorted(id_b.instance_markers),
            },
        },
    }


def rule_relation(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    weights: MatchWeights | dict[str, float] | None = None,
) -> tuple[Relation, float]:
    """Identity-aware pairwise relation (positive evidence required for SAME_EVENT)."""
    explained = explain_relation(a, b, weights=weights)
    return str(explained["decision"]), float(explained["confidence"])


def llm_relation_judge(a: FingerprintCard, b: FingerprintCard) -> Relation | None:
    """Optional LLM judge for ambiguous pairs. Returns None if unavailable."""
    try:
        from gni.core.config import get_settings

        settings = get_settings()
        key = getattr(settings, "deepseek_api_key", None) or getattr(
            settings, "DEEPSEEK_API_KEY", None
        )
        if not key:
            import os

            key = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("GNI_DEEPSEEK_API_KEY")
        if not key:
            return None
    except Exception:
        return None

    try:
        import json
        import urllib.request

        prompt = (
            "Compare two event fingerprints. Reply JSON only: "
            '{"relation":"SAME_EVENT|RELATED_SUB_EVENT|SAME_TOPIC_DIFFERENT_EVENT|UNRELATED|INSUFFICIENT"}\n'
            f"A: {json.dumps(a.to_fingerprint_dict(), ensure_ascii=False)}\n"
            f"B: {json.dumps(b.to_fingerprint_dict(), ensure_ascii=False)}"
        )
        body = json.dumps(
            {
                "model": "deepseek-chat",
                "messages": [{"role": "user", "content": prompt}],
                "temperature": 0,
            }
        ).encode("utf-8")
        req = urllib.request.Request(
            "https://api.deepseek.com/chat/completions",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {key}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        try:
            from gni.events.llm_usage import record_call

            usage = payload.get("usage") or {}
            record_call(
                prompt_tokens=int(usage.get("prompt_tokens") or 0),
                completion_tokens=int(usage.get("completion_tokens") or 0),
                note="relation_judge",
            )
        except Exception:
            pass
        text = payload["choices"][0]["message"]["content"]
        m = re.search(r"\{[^}]+\}", text)
        if not m:
            return None
        rel = json.loads(m.group())["relation"]
        allowed = {
            "SAME_EVENT",
            "RELATED_SUB_EVENT",
            "SAME_TOPIC_DIFFERENT_EVENT",
            "UNRELATED",
            "INSUFFICIENT",
        }
        return rel if rel in allowed else None
    except Exception:
        return None


def resolve_relation(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    use_llm: bool = True,
    weights: MatchWeights | dict[str, float] | None = None,
) -> tuple[Relation, float]:
    rel, score = rule_relation(a, b, weights=weights)
    if rel == "INSUFFICIENT" and AMBIGUOUS_LOW <= score < AMBIGUOUS_HIGH and use_llm:
        judged = llm_relation_judge(a, b)
        if judged:
            return judged, score
    return rel, score
