"""Deterministic FakeProvider for tests: echoes context-derived text and emits citation markers."""

from __future__ import annotations

import json
import re
from collections.abc import Iterator, Sequence

from intellidoc_ml.genai.providers.base import LLMResponse, Message


class FakeProvider:
    name = "fake"

    def __init__(self, model: str = "fake-1", invalid_marker: bool = True) -> None:
        self.model = model
        self.invalid_marker = invalid_marker
        self.calls: list[list[Message]] = []

    def _answer(self, messages: Sequence[Message]) -> str:
        user = messages[-1].content
        blocks = re.findall(r"^\[(\d+)\][^\n]*\n<<<\n(.*?)\n>>>", user, re.S | re.M)
        if '"summary"' in user or "JSON" in user:
            first = re.sub(r"\s+", " ", user.split("<<<", 1)[-1])[:200].strip()
            return json.dumps({"summary": f"Summary: {first}", "key_points": ["fake point"]})
        if not blocks:
            return "Not found in the provided documents."
        n, text = blocks[0]
        sentence = re.split(r"(?<=[.!?])\s+", text.strip())[0][:200]
        extra = " [99]" if self.invalid_marker else ""
        return f"{sentence} [{n}]{extra}"

    def complete(
        self, messages: Sequence[Message], *, temperature: float = 0.2, max_tokens: int = 1024, json_mode: bool = False
    ) -> LLMResponse:
        self.calls.append(list(messages))
        text = self._answer(messages)
        return LLMResponse(
            text=text,
            model=self.model,
            input_tokens=sum(len(m.content) // 4 for m in messages),
            output_tokens=len(text) // 4,
        )

    def stream(self, messages: Sequence[Message], *, temperature: float = 0.2, max_tokens: int = 1024) -> Iterator[str]:
        self.calls.append(list(messages))
        text = self._answer(messages)
        for i in range(0, len(text), 3):
            yield text[i : i + 3]
