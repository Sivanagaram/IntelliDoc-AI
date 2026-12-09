"""Settings for intellidoc_ml, read from environment variables (stdlib only, no heavy imports)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]


def _env(name: str, default: str | None = None) -> str | None:
    val = os.environ.get(name)
    if val is None or val.strip() == "":
        return default
    return val.strip()


@dataclass(frozen=True)
class MLSettings:
    data_dir: Path
    ocr_lang: str = "en"
    pdf_dpi: int = 200
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    llm_provider: str = "gemini"
    gemini_api_key: str | None = None
    openai_api_key: str | None = None
    gemini_model: str = "gemini-2.5-flash"
    openai_model: str = "gpt-4o-mini"
    llm_timeout_s: float = 30.0
    llm_max_retries: int = 3
    classifier_version: str | None = None
    extra: dict[str, str] = field(default_factory=dict)

    @property
    def models_dir(self) -> Path:
        return self.data_dir / "models"

    @property
    def faiss_dir(self) -> Path:
        return self.data_dir / "faiss"

    @property
    def hf_cache_dir(self) -> Path:
        return self.models_dir / "hf"

    def api_key_for(self, provider: str) -> str | None:
        if provider == "gemini":
            return self.gemini_api_key
        if provider == "openai":
            return self.openai_api_key
        return None


@lru_cache(maxsize=1)
def get_settings() -> MLSettings:
    data_dir = Path(_env("ML_DATA_DIR") or str(_REPO_ROOT / "data")).resolve()
    return MLSettings(
        data_dir=data_dir,
        ocr_lang=_env("ML_OCR_LANG", "en") or "en",
        pdf_dpi=int(_env("ML_PDF_DPI", "200") or 200),
        embedding_model=_env("ML_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")
        or "sentence-transformers/all-MiniLM-L6-v2",
        llm_provider=(_env("LLM_PROVIDER", "gemini") or "gemini").lower(),
        gemini_api_key=_env("GEMINI_API_KEY") or _env("GOOGLE_API_KEY"),
        openai_api_key=_env("OPENAI_API_KEY"),
        gemini_model=_env("GEMINI_MODEL", "gemini-2.5-flash") or "gemini-2.5-flash",
        openai_model=_env("OPENAI_MODEL", "gpt-4o-mini") or "gpt-4o-mini",
        llm_timeout_s=float(_env("ML_LLM_TIMEOUT_S", "30") or 30),
        llm_max_retries=int(_env("ML_LLM_MAX_RETRIES", "3") or 3),
        classifier_version=_env("ML_CLASSIFIER_VERSION"),
    )


def reset_settings_cache() -> None:
    get_settings.cache_clear()
