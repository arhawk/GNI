#!/usr/bin/env python3
"""Tiny LLM connectivity smoke test (no secrets printed).

Usage (from repo root, with .env configured):
  python scripts/llm_smoke_test.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from gni.analysis.deepseek import DeepSeekLLMProvider, chat_completions_url  # noqa: E402
from gni.core.config import get_settings  # noqa: E402


def _redact_url(url: str) -> str:
    """Keep host + path shape; never include query/auth fragments."""
    try:
        from urllib.parse import urlsplit

        parts = urlsplit(url)
        return f"{parts.scheme}://{parts.netloc}{parts.path}"
    except Exception:
        return "<unparseable-url>"


def main() -> int:
    get_settings.cache_clear()
    settings = get_settings()
    key_set = bool((settings.llm_api_key or "").strip())
    endpoint = chat_completions_url(settings.llm_base_url)
    print(
        json.dumps(
            {
                "phase": "config",
                "provider": settings.llm_provider,
                "model": settings.llm_model,
                "endpoint": _redact_url(endpoint),
                "api_key_set": key_set,
                "api_key_len": len(settings.llm_api_key or "") if key_set else 0,
            },
            ensure_ascii=False,
        )
    )
    if not key_set:
        print(json.dumps({"ok": False, "error": "GNI_LLM_API_KEY is empty"}, ensure_ascii=False))
        return 2

    provider = DeepSeekLLMProvider(settings)
    t0 = time.monotonic()
    try:
        result = provider.generate_json(
            system_prompt='Return ONLY a JSON object like {"pong":true,"echo":"<model>"}.',
            user_prompt="ping",
            temperature=0,
            max_tokens=64,
            timeout=45.0,
            max_retries=1,
        )
    except Exception as exc:
        latency_ms = int((time.monotonic() - t0) * 1000)
        print(
            json.dumps(
                {
                    "ok": False,
                    "latency_ms": latency_ms,
                    "provider": settings.llm_provider,
                    "model_requested": settings.llm_model,
                    "error_type": type(exc).__name__,
                    "error": str(exc)[:400],
                },
                ensure_ascii=False,
            )
        )
        return 1

    print(
        json.dumps(
            {
                "ok": True,
                "latency_ms": result.latency_ms,
                "provider": result.provider,
                "model_echoed": result.model_version,
                "model_requested": settings.llm_model,
                "prompt_tokens": result.prompt_tokens,
                "completion_tokens": result.completion_tokens,
                "parsed_keys": sorted(result.parsed.keys()) if isinstance(result.parsed, dict) else [],
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
