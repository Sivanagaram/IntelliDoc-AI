"""Versioned jinja2 prompt templates. Each file has a ``{# system #}`` and a ``{# user #}`` section."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any

PROMPT_DIR = Path(__file__).parent


@lru_cache(maxsize=16)
def _load(name: str) -> tuple[Any, Any]:
    from jinja2 import Environment, StrictUndefined

    env = Environment(undefined=StrictUndefined, autoescape=False, trim_blocks=False, keep_trailing_newline=False)
    raw = (PROMPT_DIR / f"{name}.jinja").read_text(encoding="utf-8")
    _, rest = raw.split("{# system #}", 1)
    system, user = rest.split("{# user #}", 1)
    return env.from_string(system.strip()), env.from_string(user.strip())


def render(name: str, **kwargs: Any) -> tuple[str, str]:
    """Render prompt ``name`` (e.g. 'rag_answer_v1') -> (system, user)."""
    s, u = _load(name)
    return s.render(**kwargs), u.render(**kwargs)
