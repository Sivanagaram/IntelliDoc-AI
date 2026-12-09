"""Provider factory. Returns None when the requested provider has no API key (caller uses extractive)."""

from __future__ import annotations

import logging
import threading
from typing import Any

from intellidoc_ml.config import get_settings
from intellidoc_ml.genai.providers.base import LLMProvider

log = logging.getLogger(__name__)
_LOCK = threading.Lock()
_CACHE: dict[str, Any] = {}
_OVERRIDES: dict[str, LLMProvider] = {}

EXTRACTIVE = "extractive"


def register_provider(name: str, provider: LLMProvider) -> None:
    """Register a provider instance under a name (used by tests to inject FakeProvider)."""
    _OVERRIDES[name] = provider


def resolve_name(requested: str | None) -> str:
    s = get_settings()
    name = (requested or s.llm_provider or "gemini").lower()
    if name in _OVERRIDES or name == EXTRACTIVE:
        return name
    if name in ("gemini", "openai") and s.api_key_for(name):
        return name
    other = "openai" if name == "gemini" else "gemini"
    if requested is None and s.api_key_for(other):
        return other
    return EXTRACTIVE


def get_provider(requested: str | None) -> LLMProvider | None:
    name = resolve_name(requested)
    if name == EXTRACTIVE:
        return None
    if name in _OVERRIDES:
        return _OVERRIDES[name]
    s = get_settings()
    with _LOCK:
        if name not in _CACHE:
            key = s.api_key_for(name)
            assert key
            if name == "gemini":
                from intellidoc_ml.genai.providers.gemini import GeminiProvider

                _CACHE[name] = GeminiProvider(key, s.gemini_model, s.llm_timeout_s, s.llm_max_retries)
            else:
                from intellidoc_ml.genai.providers.openai_provider import OpenAIProvider

                _CACHE[name] = OpenAIProvider(key, s.openai_model, s.llm_timeout_s, s.llm_max_retries)
        provider: LLMProvider = _CACHE[name]
        return provider
