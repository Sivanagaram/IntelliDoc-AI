"""Ordered stage registry: stage key -> 'module:Class'."""
from __future__ import annotations

import importlib
from functools import lru_cache
from typing import Any

STAGES: dict[str, str] = {
    "preprocess": "app.modules.documents.stage_preprocess:PreprocessStage",
    "ocr": "app.modules.ocr.stage:OCRStage",
    "classify": "app.modules.extraction.stage_classify:ClassifyStage",
    "extract": "app.modules.extraction.stage_extract:ExtractStage",
    "embed_index": "app.modules.search.stage:EmbedIndexStage",
    "risk": "app.modules.risk.stage:RiskStage",
    "summarize": "app.modules.genai.stage:SummarizeStage",
}

NON_FATAL_STAGES = {"summarize"}


@lru_cache
def load_stage(key: str) -> Any:
    mod, _, cls = STAGES[key].partition(":")
    return getattr(importlib.import_module(mod), cls)()
