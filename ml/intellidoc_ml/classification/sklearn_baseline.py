"""v1 document classifier: TF-IDF (word 1-2 + char_wb 3-5) -> LogisticRegression, isotonic-calibrated."""

from __future__ import annotations

import json
import logging
import platform
import re
import time
from pathlib import Path
from typing import Any

import numpy as np

from intellidoc_ml.contracts import DOC_TYPES

log = logging.getLogger(__name__)

MODEL_NAME = "doc-classifier"
VERSION = "1.0.0"
MAX_CHARS = 12000  # ~ first 3 pages


def prepare_text(text: str) -> str:
    text = text[:MAX_CHARS].lower()
    text = re.sub(r"\d", "0", text)  # digits carry little class signal and explode the vocabulary
    return re.sub(r"[ \t]+", " ", text)


def build_pipeline(seed: int = 13) -> Any:
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import FeatureUnion, Pipeline

    features = FeatureUnion(
        [
            (
                "word",
                TfidfVectorizer(
                    analyzer="word",
                    ngram_range=(1, 2),
                    max_features=50000,
                    sublinear_tf=True,
                    min_df=2,
                    token_pattern=r"(?u)\b\w[\w'.#/-]*\b",
                ),
            ),
            (
                "char",
                TfidfVectorizer(
                    analyzer="char_wb", ngram_range=(3, 5), max_features=80000, sublinear_tf=True, min_df=3
                ),
            ),
        ]
    )
    lr = LogisticRegression(C=4.0, class_weight="balanced", max_iter=2000, random_state=seed)
    clf = CalibratedClassifierCV(lr, method="isotonic", cv=3)
    return Pipeline([("prep_features", features), ("clf", clf)])


def expected_calibration_error(probs: np.ndarray, y_true: np.ndarray, n_bins: int = 15) -> float:
    conf = probs.max(axis=1)
    pred = probs.argmax(axis=1)
    correct = (pred == y_true).astype(float)
    bins = np.linspace(0, 1, n_bins + 1)
    ece = 0.0
    for lo, hi in zip(bins[:-1], bins[1:], strict=True):
        m = (conf > lo) & (conf <= hi)
        if m.any():
            ece += m.mean() * abs(correct[m].mean() - conf[m].mean())
    return float(ece)


def train(out_dir: Path, n_per_class: int = 450, seed: int = 13) -> dict[str, Any]:
    """Generate synthetic data, train, evaluate on a stratified held-out split and save the artefact."""
    import joblib
    import sklearn
    from sklearn.metrics import classification_report, confusion_matrix, f1_score
    from sklearn.model_selection import train_test_split

    from intellidoc_ml.synth.documents import generate

    t0 = time.time()
    texts, labels = generate(n_per_class, seed=seed)
    x = [prepare_text(t) for t in texts]
    x_tr, x_te, y_tr, y_te = train_test_split(x, labels, test_size=0.2, stratify=labels, random_state=seed)
    pipe = build_pipeline(seed)
    pipe.fit(x_tr, y_tr)
    classes = list(pipe.classes_)
    probs = pipe.predict_proba(x_te)
    pred = [classes[i] for i in probs.argmax(axis=1)]
    y_idx = np.array([classes.index(y) for y in y_te])

    # Independent harder test: a fresh seed and heavier OCR noise than training.
    t_hard, l_hard = generate(max(40, n_per_class // 5), seed=seed + 1000, noise=(0.08, 0.15))
    p_hard = pipe.predict([prepare_text(t) for t in t_hard])

    metrics: dict[str, Any] = {
        "model": MODEL_NAME,
        "version": VERSION,
        "framework": f"scikit-learn {sklearn.__version__}",
        "n_train": len(x_tr),
        "n_test": len(x_te),
        "macro_f1": round(float(f1_score(y_te, pred, average="macro")), 4),
        "accuracy": round(float(np.mean(np.array(pred) == np.array(y_te))), 4),
        "ece": round(expected_calibration_error(probs, y_idx), 4),
        "macro_f1_heavy_noise_fresh_seed": round(float(f1_score(l_hard, p_hard, average="macro")), 4),
        "per_class": classification_report(y_te, pred, output_dict=True, zero_division=0),
        "confusion_matrix": {"labels": classes, "matrix": confusion_matrix(y_te, pred, labels=classes).tolist()},
        "train_seconds": round(time.time() - t0, 1),
        "data": "synthetic (intellidoc_ml.synth.documents, Faker multi-locale + OCR noise)",
    }
    out_dir.mkdir(parents=True, exist_ok=True)
    joblib.dump({"pipeline": pipe, "classes": classes, "version": VERSION}, out_dir / "model.joblib", compress=3)
    config = {
        "n_per_class": n_per_class,
        "seed": seed,
        "test_size": 0.2,
        "max_chars": MAX_CHARS,
        "word_ngrams": [1, 2],
        "char_ngrams": [3, 5],
        "C": 4.0,
        "calibration": "isotonic, cv=3",
        "python": platform.python_version(),
    }
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    (out_dir / "config.json").write_text(json.dumps(config, indent=2))
    (out_dir / "model_card.md").write_text(_model_card(metrics, config))
    log.info("trained %s %s macro-F1=%.4f ECE=%.4f", MODEL_NAME, VERSION, metrics["macro_f1"], metrics["ece"])
    return metrics


def _model_card(m: dict[str, Any], cfg: dict[str, Any]) -> str:
    rows = "\n".join(
        f"| {c} | {m['per_class'][c]['precision']:.3f} | {m['per_class'][c]['recall']:.3f} "
        f"| {m['per_class'][c]['f1-score']:.3f} |"
        for c in DOC_TYPES
        if c in m["per_class"]
    )
    return f"""# Model card: {MODEL_NAME} {VERSION}

**Task:** document type classification into {len(DOC_TYPES)} classes ({", ".join(DOC_TYPES)}).
**Model:** TF-IDF word 1-2-grams + char_wb 3-5-grams -> LogisticRegression(C=4, balanced), isotonic calibration (cv=3).
**Framework:** {m["framework"]}
**Data:** {m["data"]}. {m["n_train"]} train / {m["n_test"]} held-out (stratified 80/20). Config: `config.json`.

## Metrics (held-out)
- macro-F1: **{m["macro_f1"]}**, accuracy {m["accuracy"]}, ECE {m["ece"]}
- macro-F1 on a fresh-seed, heavier-OCR-noise set: {m["macro_f1_heavy_noise_fresh_seed"]}

| class | precision | recall | F1 |
|---|---|---|---|
{rows}

## Intended use and limitations
Routing documents to field extractors and risk rules; the calibrated confidence drives the review queue.
Trained only on synthetic, English-dominant text, so real-world accuracy will be lower than the numbers above,
especially for unusual layouts or non-English documents. Retrain with review-corrected exports when available.
"""


class SklearnDocClassifier:
    def __init__(self, artefact_dir: Path) -> None:
        import joblib

        bundle = joblib.load(artefact_dir / "model.joblib")
        self.pipeline = bundle["pipeline"]
        self.classes: list[str] = list(bundle["classes"])
        self.version: str = str(bundle.get("version", VERSION))
        self.artefact_dir = artefact_dir

    def predict_proba(self, text: str) -> dict[str, float]:
        probs = self.pipeline.predict_proba([prepare_text(text)])[0]
        out = {c: 0.0 for c in DOC_TYPES}
        for c, p in zip(self.classes, probs, strict=True):
            out[c] = float(p)
        s = sum(out.values()) or 1.0
        return {c: round(v / s, 6) for c, v in out.items()}
