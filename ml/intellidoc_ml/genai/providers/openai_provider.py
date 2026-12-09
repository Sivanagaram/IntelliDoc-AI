"""OpenAI provider (openai SDK, chat completions) with timeouts, retries and streaming."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from typing import Any

from intellidoc_ml.genai.providers.base import LLMResponse, Message, usage_int, with_retries


class OpenAIProvider:
    name = "openai"

    def __init__(self, api_key: str, model: str, timeout_s: float = 30.0, max_retries: int = 3) -> None:
        from openai import OpenAI

        self.client = OpenAI(api_key=api_key, timeout=timeout_s, max_retries=0)
        self.model = model
        self.max_retries = max_retries

    @staticmethod
    def _msgs(messages: Sequence[Message]) -> Any:
        return [{"role": m.role, "content": m.content} for m in messages]

    def complete(
        self, messages: Sequence[Message], *, temperature: float = 0.2, max_tokens: int = 1024, json_mode: bool = False
    ) -> LLMResponse:
        kwargs: dict[str, Any] = {
            "model": self.model,
            "messages": self._msgs(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            kwargs["response_format"] = {"type": "json_object"}
        resp = with_retries(lambda: self.client.chat.completions.create(**kwargs), self.max_retries)
        usage = getattr(resp, "usage", None)
        return LLMResponse(
            text=resp.choices[0].message.content or "",
            model=self.model,
            input_tokens=usage_int(getattr(usage, "prompt_tokens", None)),
            output_tokens=usage_int(getattr(usage, "completion_tokens", None)),
        )

    def stream(self, messages: Sequence[Message], *, temperature: float = 0.2, max_tokens: int = 1024) -> Iterator[str]:
        stream: Any = with_retries(
            lambda: self.client.chat.completions.create(
                model=self.model,
                messages=self._msgs(messages),
                temperature=temperature,
                max_tokens=max_tokens,
                stream=True,
            ),
            self.max_retries,
        )
        for chunk in stream:
            if chunk.choices and chunk.choices[0].delta and chunk.choices[0].delta.content:
                yield chunk.choices[0].delta.content
