"""Process-local LLM usage counters for event rebuild reporting."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class LlmUsageCounter:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    notes: list[str] = field(default_factory=list)

    def add(
        self,
        *,
        calls: int = 1,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        note: str | None = None,
    ) -> None:
        self.calls += calls
        self.prompt_tokens += prompt_tokens
        self.completion_tokens += completion_tokens
        if note:
            self.notes.append(note)

    def as_dict(self) -> dict[str, int | list[str]]:
        return {
            "llm_calls": self.calls,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.prompt_tokens + self.completion_tokens,
            "notes": list(self.notes),
        }


_ACTIVE: LlmUsageCounter | None = None


def reset_usage() -> LlmUsageCounter:
    global _ACTIVE
    _ACTIVE = LlmUsageCounter()
    return _ACTIVE


def get_usage() -> LlmUsageCounter:
    global _ACTIVE
    if _ACTIVE is None:
        _ACTIVE = LlmUsageCounter()
    return _ACTIVE


def record_call(
    *,
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    note: str | None = None,
) -> None:
    get_usage().add(
        calls=1,
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        note=note,
    )
