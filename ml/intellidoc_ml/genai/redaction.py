"""PII redaction with typed placeholders ([EMAIL_1]) and guaranteed re-hydration of outputs.

Policy:
- Redaction exists only to keep PII from leaving the machine. The genai entrypoints redact **only** when the
  resolved provider is external (gemini/openai). The local ``extractive`` provider works on the original text.
- Every text returned to callers is passed through ``rehydrate``: placeholders resolve to their original value,
  and any placeholder that cannot be resolved becomes the neutral ``[redacted]``. Outputs therefore never
  contain ``[LABEL_n]`` tokens.
- ``redact()`` (the public facade function) registers its placeholders in a process-wide registry
  (``REGISTRY``). Text that a caller pre-redacted with it can therefore be restored by ``unredact()`` before
  local processing, and in re-hydration. Placeholders from the registry are globally numbered, so they
  never collide across calls.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field

from intellidoc_ml.contracts import EntityResult
from intellidoc_ml.nlp.patterns import PII_LABELS, find_rule_entities

REDACTED = "[redacted]"
_LABELS_RX = "|".join(sorted(PII_LABELS, key=len, reverse=True))
PLACEHOLDER_RE = re.compile(rf"\[(?:{_LABELS_RX})_\d+\]")
_MAX_PLACEHOLDER_LEN = max(len(lbl) for lbl in PII_LABELS) + 10


class PlaceholderRegistry:
    """Thread-safe, bounded (LRU) process-wide placeholder <-> original mapping."""

    def __init__(self, max_entries: int = 200_000) -> None:
        self._lock = threading.Lock()
        self._by_ph: OrderedDict[str, str] = OrderedDict()
        self._by_key: dict[tuple[str, str], str] = {}
        self._counts: dict[str, int] = {}
        self.max_entries = max_entries

    def placeholder(self, label: str, original: str) -> str:
        key = (label, " ".join(original.split()))
        with self._lock:
            ph = self._by_key.get(key)
            if ph is not None and ph in self._by_ph:
                self._by_ph.move_to_end(ph)
                return ph
            self._counts[label] = self._counts.get(label, 0) + 1
            ph = f"[{label}_{self._counts[label]}]"
            self._by_key[key] = ph
            self._by_ph[ph] = original
            while len(self._by_ph) > self.max_entries:
                old, val = self._by_ph.popitem(last=False)
                self._by_key.pop((old[1:].rsplit("_", 1)[0], " ".join(val.split())), None)
            return ph

    def lookup(self, ph: str) -> str | None:
        with self._lock:
            return self._by_ph.get(ph)


REGISTRY = PlaceholderRegistry()


@dataclass
class Redactor:
    """Per-request redactor. With ``registry`` set, placeholders are shared process-wide."""

    registry: PlaceholderRegistry | None = None
    mapping: dict[str, str] = field(default_factory=dict)  # placeholder -> original
    _reverse: dict[tuple[str, str], str] = field(default_factory=dict)
    _counts: dict[str, int] = field(default_factory=dict)

    def placeholder(self, label: str, original: str) -> str:
        if self.registry is not None:
            ph = self.registry.placeholder(label, original)
            self.mapping[ph] = original
            return ph
        key = (label, " ".join(original.split()))
        if key not in self._reverse:
            self._counts[label] = self._counts.get(label, 0) + 1
            ph = f"[{label}_{self._counts[label]}]"
            self._reverse[key] = ph
            self.mapping[ph] = original
        return self._reverse[key]

    def redact(self, text: str, entities: Sequence[EntityResult] = ()) -> str:
        spans: list[tuple[str, str]] = [(e.label, e.text) for e in entities if e.is_pii and len(e.text) >= 3]
        spans += [(m.label, m.text) for m in find_rule_entities(text) if m.label in PII_LABELS]
        for label, original in sorted(set(spans), key=lambda s: -len(s[1])):
            if PLACEHOLDER_RE.fullmatch(original):
                continue
            ph = self.placeholder(label, original)
            text = re.sub(re.escape(original).replace(r"\ ", r"\s+"), ph, text)
        return text

    def resolve(self, ph: str) -> str | None:
        if ph in self.mapping:
            return self.mapping[ph]
        return (self.registry or REGISTRY).lookup(ph)

    def rehydrate(self, text: str) -> str:
        """Replace every PII placeholder with its original value, or with [redacted] if unknown."""
        return PLACEHOLDER_RE.sub(lambda m: self.resolve(m.group(0)) or REDACTED, text)


def redact(text: str, entities: Sequence[EntityResult]) -> str:
    """Facade redaction. Placeholders are registered process-wide so they can be restored later."""
    return Redactor(registry=REGISTRY).redact(text, entities)


def unredact(text: str) -> str:
    """Restore placeholders produced by ``redact()`` in this process; unknown ones are left untouched."""
    return PLACEHOLDER_RE.sub(lambda m: REGISTRY.lookup(m.group(0)) or m.group(0), text)


def rehydrate(text: str, redactor: Redactor | None = None) -> str:
    """Final output pass: no placeholder token ever survives."""
    return (redactor or Redactor(registry=REGISTRY)).rehydrate(text)


class StreamRehydrator:
    """Re-hydrates placeholders in streamed text, including ones split across token boundaries."""

    def __init__(self, redactor: Redactor | None = None) -> None:
        self.redactor = redactor or Redactor(registry=REGISTRY)
        self.buf = ""

    def feed(self, piece: str) -> str:
        self.buf += piece
        out: list[str] = []
        while self.buf:
            i = self.buf.find("[")
            if i < 0:
                out.append(self.buf)
                self.buf = ""
                break
            out.append(self.buf[:i])
            self.buf = self.buf[i:]
            j = self.buf.find("]")
            if j < 0:
                if len(self.buf) < _MAX_PLACEHOLDER_LEN and re.fullmatch(r"\[[A-Z_]*\d*", self.buf):
                    break  # could still become a placeholder: wait for more text
                out.append(self.buf[0])
                self.buf = self.buf[1:]
                continue
            cand = self.buf[: j + 1]
            if PLACEHOLDER_RE.fullmatch(cand):
                out.append(self.redactor.rehydrate(cand))
                self.buf = self.buf[j + 1 :]
            else:
                out.append(self.buf[0])
                self.buf = self.buf[1:]
        return "".join(out)

    def flush(self) -> str:
        rest, self.buf = self.buf, ""
        return self.redactor.rehydrate(rest)
