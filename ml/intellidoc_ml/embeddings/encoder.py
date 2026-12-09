"""Sentence-transformers encoder (L2-normalised float32), lazily loaded and cached per model name."""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Sequence
from typing import Any

import numpy as np

from intellidoc_ml.config import get_settings

log = logging.getLogger(__name__)

KNOWN_DIMS = {
    "sentence-transformers/all-MiniLM-L6-v2": 384,
    "sentence-transformers/all-MiniLM-L12-v2": 384,
    "sentence-transformers/all-mpnet-base-v2": 768,
    "intfloat/multilingual-e5-base": 768,
    "intfloat/multilingual-e5-small": 384,
}
_LOCK = threading.Lock()
_MODELS: dict[str, Any] = {}


class Encoder:
    def __init__(self, model_name: str | None = None) -> None:
        self.model_name = model_name or get_settings().embedding_model
        self._dim: int | None = KNOWN_DIMS.get(self.model_name)
        self.is_e5 = "e5" in self.model_name.lower()

    def _model(self) -> Any:
        with _LOCK:
            m = _MODELS.get(self.model_name)
            if m is None:
                import torch  # noqa: F401  (load torch DLLs before anything paddle-related on Windows)
                from sentence_transformers import SentenceTransformer

                cache = get_settings().hf_cache_dir
                cache.mkdir(parents=True, exist_ok=True)
                local_only = os.environ.get("HF_HUB_OFFLINE") == "1"
                log.info("loading embedding model %s (cache=%s)", self.model_name, cache)
                m = SentenceTransformer(
                    self.model_name, device="cpu", cache_folder=str(cache), local_files_only=local_only
                )
                _MODELS[self.model_name] = m
                dim_fn = getattr(m, "get_embedding_dimension", None) or m.get_sentence_embedding_dimension
                self._dim = int(dim_fn() or 0) or self._dim
            return m

    @property
    def dim(self) -> int:
        if self._dim is None:
            self._model()
        assert self._dim is not None
        return self._dim

    def encode(self, texts: Sequence[str], kind: str = "passage", batch_size: int = 64) -> np.ndarray:
        if len(texts) == 0:
            return np.zeros((0, self.dim), dtype=np.float32)
        items = [t if t.strip() else " " for t in texts]
        if self.is_e5:
            items = [f"{'query' if kind == 'query' else 'passage'}: {t}" for t in items]
        model = self._model()
        vecs = model.encode(
            items, batch_size=batch_size, convert_to_numpy=True, normalize_embeddings=True, show_progress_bar=False
        )
        vecs = np.asarray(vecs, dtype=np.float32)
        norms = np.linalg.norm(vecs, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        return np.ascontiguousarray(vecs / norms, dtype=np.float32)


_DEFAULT: dict[str, Encoder] = {}


def get_encoder(model_name: str | None = None) -> Encoder:
    name = model_name or get_settings().embedding_model
    enc = _DEFAULT.get(name)
    if enc is None:
        enc = Encoder(name)
        _DEFAULT[name] = enc
    return enc
