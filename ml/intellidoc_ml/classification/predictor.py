"""Classifier loader + hot reload. Serves whichever version is active (v1 sklearn or v2 torch).

The active version comes from ``intellidoc_ml.model_store`` (runtime ``reload_model`` > env > ACTIVE file >
1.0.0 > newest). If the default v1 artefact is missing it is trained on first use (with a warning).
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Protocol

from intellidoc_ml import model_store
from intellidoc_ml.classification.sklearn_baseline import MODEL_NAME, VERSION, SklearnDocClassifier, train
from intellidoc_ml.contracts import DOC_TYPES, ClassificationResult, DocumentText

log = logging.getLogger(__name__)
_LOCK = threading.Lock()
_MODEL: DocClassifierModel | None = None


class DocClassifierModel(Protocol):
    version: str
    classes: list[str]

    def predict_proba(self, text: str) -> dict[str, float]: ...


def artefact_dir(version: str | None = None) -> Path:
    return model_store.model_root(MODEL_NAME) / (version or model_store.active_version(MODEL_NAME))


def load_classifier(d: Path) -> DocClassifierModel:
    if (d / "model.pt").exists():
        from intellidoc_ml.classification.torch_model import TorchDocClassifier

        return TorchDocClassifier(d)
    return SklearnDocClassifier(d)


def get_classifier() -> DocClassifierModel:
    global _MODEL
    with _LOCK:
        if _MODEL is None:
            d = artefact_dir()
            if not model_store.is_complete(MODEL_NAME, d):
                if d.name != VERSION:
                    raise ValueError(f"active classifier version {d.name} has no artefact at {d}")
                log.warning("classifier artefact missing at %s; training on synthetic data now (~1-2 min)", d)
                train(d)
            _MODEL = load_classifier(d)
        return _MODEL


def reload(version: str) -> None:
    """Load ``version`` fully, then swap it in under the lock (in-flight calls keep the old object)."""
    global _MODEL
    d = model_store.require_artefact(MODEL_NAME, version)
    new = load_classifier(d)
    with _LOCK:
        _MODEL = new
        model_store.set_active(MODEL_NAME, version)
    log.info("doc-classifier now serving %s", version)


def classify(text: DocumentText) -> ClassificationResult:
    model = get_classifier()  # one snapshot per call
    full = text.full_text()
    if not full.strip():
        probs = {c: 0.0 for c in DOC_TYPES}
        probs["other"] = 1.0
        return ClassificationResult("other", 0.0, probs, MODEL_NAME, model.version)
    probs = model.predict_proba(full)
    best = max(probs, key=lambda c: probs[c])
    return ClassificationResult(
        doc_type=best,
        confidence=round(probs[best], 4),
        probabilities=probs,
        model_name=MODEL_NAME,
        model_version=model.version,
    )
