"""Gemini provider (google-genai SDK) with timeouts, retries and streaming."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from intellidoc_ml.genai.providers.base import LLMResponse, Message, split_system, usage_int, with_retries


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout_s: float = 30.0, max_retries: int = 3) -> None:
        from google import genai
        from google.genai import types

        self._types = types
        self.client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=int(timeout_s * 1000)))
        self.model = model
        self.max_retries = max_retries

    def _request(
        self, messages: Sequence[Message], temperature: float, max_tokens: int, json_mode: bool
    ) -> tuple[list[Any], Any]:
        t = self._types
        system, rest = split_system(messages)
        contents = [
            t.Content(role="model" if m.role == "assistant" else "user", parts=[t.Part(text=m.content)]) for m in rest
        ]
        config = t.GenerateContentConfig(
            system_instruction=system or None,
            temperature=temperature,
            max_output_tokens=max_tokens,
            response_mime_type="application/json" if json_mode else None,
        )
        return contents, config

    def complete(
        self, messages: Sequence[Message], *, temperature: float = 0.2, max_tokens: int = 1024, json_mode: bool = False
    ) -> LLMResponse:
        contents, config = self._request(messages, temperature, max_tokens, json_mode)
        resp = with_retries(
            lambda: self.client.models.generate_content(model=self.model, contents=contents, config=config),
            self.max_retries,
        )
        um = getattr(resp, "usage_metadata", None)
        return LLMResponse(
            text=resp.text or "",
            model=self.model,
            input_tokens=usage_int(getattr(um, "prompt_token_count", None)),
            output_tokens=usage_int(getattr(um, "candidates_token_count", None)),
        )

    def stream(self, messages: Sequence[Message], *, temperature: float = 0.2, max_tokens: int = 1024) -> Iterator[str]:
        contents, config = self._request(messages, temperature, max_tokens, False)
        it = with_retries(
            lambda: iter(
                self.client.models.generate_content_stream(model=self.model, contents=contents, config=config)
            ),
            self.max_retries,
        )
        for chunk in it:
            if getattr(chunk, "text", None):
                yield str(chunk.text)
