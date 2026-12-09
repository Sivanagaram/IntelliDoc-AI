"""Shared fixtures. Tests use the real trained artefacts and locally cached models; no network access."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import pytest

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")
os.environ.setdefault("PADDLE_PDX_DISABLE_MODEL_SOURCE_CHECK", "True")
for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY"):
    os.environ.pop(k, None)

import torch  # noqa: E402,F401  (Windows: load torch DLLs before paddle)

from intellidoc_ml.contracts import DocumentText  # noqa: E402
from intellidoc_ml.service import get_ml_service  # noqa: E402

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
MIMES = {
    ".pdf": "application/pdf",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}


def sample_files() -> list[Path]:
    return sorted(p for p in SAMPLES.iterdir() if p.suffix in MIMES)


@pytest.fixture(scope="session")
def svc() -> Any:
    return get_ml_service()


@pytest.fixture(scope="session")
def docs(svc: Any) -> dict[str, DocumentText]:
    """OCR output for every sample (computed once per session; includes one real PaddleOCR run)."""
    out: dict[str, DocumentText] = {}
    for p in sample_files():
        pages = svc.preprocess(p.read_bytes(), MIMES[p.suffix])
        out[p.name] = DocumentText(tuple(svc.ocr_page(pg) for pg in pages))
    return out


class FakeHistory:
    """In-memory HistoryLookup used by tests and the smoke script."""

    def __init__(
        self,
        fields: dict[str, list[tuple[str, Any]]] | None = None,
        vendor_ibans: dict[str, set[str]] | None = None,
        vendor_stats: dict[str, dict[str, float]] | None = None,
        numeric_rows: dict[str, list[dict[str, Any]]] | None = None,
        near_dups: list[tuple[str, float]] | None = None,
    ) -> None:
        self.fields = fields or {}
        self.vendor_ibans = vendor_ibans or {}
        self.vendor_stats = vendor_stats or {}
        self.numeric_rows = numeric_rows or {}
        self.near_dups = near_dups or []

    def field_occurrences(self, key: str, value: Any) -> list[str]:
        return [doc for doc, v in self.fields.get(key, []) if str(v).casefold() == str(value).casefold()]

    def vendor_amount_stats(self, vendor: str) -> dict[str, float] | None:
        return self.vendor_stats.get(vendor)

    def vendor_bank_accounts(self, vendor: str) -> set[str]:
        return self.vendor_ibans.get(vendor, set())

    def numeric_history(self, doc_type: str, limit: int = 2000) -> list[dict[str, Any]]:
        return self.numeric_rows.get(doc_type, [])[:limit]

    def near_duplicates(self, threshold: float = 0.97) -> list[tuple[str, float]]:
        return [d for d in self.near_dups if d[1] >= threshold]


@pytest.fixture()
def empty_history() -> FakeHistory:
    return FakeHistory()
