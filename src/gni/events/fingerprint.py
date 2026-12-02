"""Event Fingerprint normalize + deterministic match scoring (Phase B)."""

from __future__ import annotations

import hashlib
import math
import re
import unicodedata
from collections import Counter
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
AUTO_LINK_THRESHOLD = 0.78
AMBIGUOUS_LOW = 0.45
AMBIGUOUS_HIGH = 0.72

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

CANDIDATE_SCHEMA_VERSION = "event_fingerprint_v0.2"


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
    """
    if not raw:
        return None
    amap = _action_map()
    s = raw.strip().lower()
    if s in amap:
        return amap[s]
    # Prefer longer synonym forms first so multiword phrases win over incidental verbs.
    for form, canon in sorted(amap.items(), key=lambda kv: -len(kv[0])):
        if form == s or form in s.split() or (len(form) >= 4 and form in s):
            return canon
    for tok in tokenize(s):
        stemmed = _stem_token(tok)
        if stemmed in amap:
            return amap[stemmed]
        if tok in amap:
            return amap[tok]
    return None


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
        return valid_action_key(self.llm_action_key) or normalize_action_key(self.action)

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
    if a.actor_text and b.actor_text and sim < 0.35:
        # Distinct non-keyed actors with low text overlap → soft conflict
        return sim, True
    return sim, False


def _action_similarity(a: FingerprintCard, b: FingerprintCard) -> tuple[float, bool]:
    if a.action_key and b.action_key:
        if a.action_key == b.action_key:
            return 1.0, False
        return 0.0, True
    # Blend RapidFuzz phrase similarity with TF-IDF over action text.
    rf = rapidfuzz_ratio(a.action_text, b.action_text)
    tf = tfidf_cosine(a.action_text, b.action_text)
    sim = 0.6 * rf + 0.4 * tf
    if a.action_text and b.action_text and sim < 0.35:
        return sim, True
    return sim, False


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
    if actor_conflict:
        raw -= 0.35
    if action_conflict:
        raw -= 0.30
    raw -= target_penalty
    if instance_conflict:
        raw -= 0.45
    elif instance_match:
        raw += 0.08
    score = max(0.0, min(1.0, raw))
    return {
        "score": score,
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


def rule_relation(
    a: FingerprintCard,
    b: FingerprintCard,
    *,
    weights: MatchWeights | dict[str, float] | None = None,
) -> tuple[Relation, float]:
    """Score two fingerprint cards with graded completeness (no key hard-gate)."""
    if a.is_insufficient or b.is_insufficient:
        return "INSUFFICIENT", 0.1
    if a.is_background or b.is_background:
        return "UNRELATED", 0.05

    detail = score_pair(a, b, weights=weights)
    score = float(detail["score"])

    # Distinct instance markers (batch/round/measure/N) never auto SAME_EVENT.
    if detail.get("instance_conflict"):
        return "SAME_TOPIC_DIFFERENT_EVENT", min(score, 0.4)

    if detail["time_note"] == "outside_window" and detail["object"] < 0.5:
        return "SAME_TOPIC_DIFFERENT_EVENT", min(score, 0.35)

    if detail["actor_conflict"] and detail["object"] < 0.5:
        if detail["object"] >= 0.4:
            return "RELATED_SUB_EVENT", max(0.3, score)
        return "SAME_TOPIC_DIFFERENT_EVENT", max(0.2, min(score, 0.4))

    if detail["action_conflict"] and detail["object"] < 0.55:
        return "UNRELATED", max(0.1, min(score, 0.35))

    if detail.get("target_conflict"):
        # Different concrete targets/scopes → related/topic at best, never auto SAME_EVENT.
        if score >= 0.45:
            return "RELATED_SUB_EVENT", min(score, 0.65)
        return "SAME_TOPIC_DIFFERENT_EVENT", score

    # Broad topic alone (weak object/action) must not become SAME_EVENT
    if detail["action"] < 0.45 and detail["object"] < 0.35:
        if detail["summary"] >= 0.4:
            return "SAME_TOPIC_DIFFERENT_EVENT", score
        return "UNRELATED", score

    # Shared actor+action keys with weak object/summary → topic cousins, not SAME_EVENT
    # (guards rare-earth vs chips when only a bare numeric id overlaps).
    if detail["object"] < 0.35 and detail["summary"] < 0.45 and not detail.get("instance_match"):
        if score >= 0.4:
            return "SAME_TOPIC_DIFFERENT_EVENT", min(score, 0.55)
        return "UNRELATED", score

    if (
        score >= SAME_THRESHOLD
        and not detail["actor_conflict"]
        and not detail["action_conflict"]
        and not detail.get("target_conflict")
        and not detail.get("instance_conflict")
        and (detail["object"] >= 0.35 or detail.get("instance_match"))
    ):
        return "SAME_EVENT", score
    if AMBIGUOUS_LOW <= score < AMBIGUOUS_HIGH:
        return "INSUFFICIENT", score
    if detail["object"] >= 0.25 and score >= 0.4:
        return "RELATED_SUB_EVENT", score
    if score >= 0.3:
        return "SAME_TOPIC_DIFFERENT_EVENT", score
    return "UNRELATED", score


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
