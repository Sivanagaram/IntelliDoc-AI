"""IsolationForest anomaly detector: global synthetic-trained models + per-org models from history (n >= 50)."""

from __future__ import annotations

import hashlib
import json
import logging
import math
import threading
import time
from collections import OrderedDict
from pathlib import Path
from typing import Any

import numpy as np

from intellidoc_ml.config import get_settings
from intellidoc_ml.risk.features import ANOMALY_DOC_TYPES, FEATURES, vectorize

log = logging.getLogger(__name__)

MODEL_NAME = "anomaly-iforest"
VERSION = "1.0.0"
ORG_MIN_ROWS = 50
SEED = 42
_LOCK = threading.Lock()
_GLOBAL: tuple[str, dict[str, dict[str, Any]]] | None = None  # (version, bundles per doc type)
_ORG_CACHE: OrderedDict[str, dict[str, Any]] = OrderedDict()


def artefact_dir(version: str | None = None) -> Path:
    if version is None:
        from intellidoc_ml import model_store

        version = model_store.active_version(MODEL_NAME)
    return get_settings().models_dir / MODEL_NAME / version


def _load_bundles(d: Path) -> dict[str, dict[str, Any]]:
    import joblib

    return {t: joblib.load(d / f"{t}.joblib") for t in ANOMALY_DOC_TYPES}


def reload(version: str) -> None:
    """Load ``version`` fully, then swap under the lock (in-flight scoring keeps the old bundles)."""
    global _GLOBAL
    from intellidoc_ml import model_store

    d = model_store.require_artefact(MODEL_NAME, version)
    bundles = _load_bundles(d)
    with _LOCK:
        _GLOBAL = (version, bundles)
        model_store.set_active(MODEL_NAME, version)


def _calibrate(model: Any, x: np.ndarray) -> tuple[float, float]:
    """score = 100*sigmoid(-k*(df - c)); c = 5th pct of normal df (-> 50), median normal df -> 10."""
    df = model.decision_function(x)
    c = float(np.percentile(df, 5))
    med = float(np.median(df))
    k = math.log(9.0) / max(1e-4, med - c)
    return k, c


def _fit(x: np.ndarray) -> dict[str, Any]:
    from sklearn.ensemble import IsolationForest

    model = IsolationForest(n_estimators=300, contamination="auto", random_state=SEED, n_jobs=1)
    model.fit(x)
    k, c = _calibrate(model, x)
    return {"model": model, "k": k, "c": c, "mean": x.mean(axis=0), "std": x.std(axis=0) + 1e-6}


def train(
    out_dir: Path | None = None, n_normal: int = 4000, n_test_normal: int = 1000, n_test_anom: int = 400
) -> dict[str, Any]:
    import joblib
    import sklearn
    from sklearn.metrics import precision_score, recall_score, roc_auc_score

    from intellidoc_ml.synth.numeric import generate

    out_dir = out_dir or artefact_dir(VERSION)
    out_dir.mkdir(parents=True, exist_ok=True)
    metrics: dict[str, Any] = {
        "model": MODEL_NAME,
        "version": VERSION,
        "framework": f"scikit-learn {sklearn.__version__}",
        "per_doc_type": {},
        "data": "synthetic feature rows (intellidoc_ml.synth.numeric)",
    }
    t0 = time.time()
    for i, dt in enumerate(ANOMALY_DOC_TYPES):
        x_tr, _ = generate(dt, n_normal, 0, seed=SEED + i)
        bundle = _fit(x_tr)
        x_te, y_te = generate(dt, n_test_normal, n_test_anom, seed=SEED + 100 + i)
        scores = _score(bundle, x_te)
        pred = (scores >= 60).astype(int)
        metrics["per_doc_type"][dt] = {
            "features": FEATURES[dt],
            "n_train": len(x_tr),
            "n_test_normal": n_test_normal,
            "n_test_anomalous": n_test_anom,
            "roc_auc": round(float(roc_auc_score(y_te, scores)), 4),
            "precision_at_60": round(float(precision_score(y_te, pred, zero_division=0)), 4),
            "recall_at_60": round(float(recall_score(y_te, pred, zero_division=0)), 4),
            "normal_score_p50": round(float(np.median(scores[y_te == 0])), 2),
            "normal_score_p95": round(float(np.percentile(scores[y_te == 0], 95)), 2),
        }
        joblib.dump(bundle, out_dir / f"{dt}.joblib", compress=3)
    metrics["train_seconds"] = round(time.time() - t0, 1)
    metrics["roc_auc_mean"] = round(float(np.mean([m["roc_auc"] for m in metrics["per_doc_type"].values()])), 4)
    (out_dir / "metrics.json").write_text(json.dumps(metrics, indent=2))
    (out_dir / "config.json").write_text(
        json.dumps(
            {
                "n_estimators": 300,
                "contamination": "auto",
                "seed": SEED,
                "n_normal": n_normal,
                "score": "100*sigmoid(-k*(df-c))",
                "finding_threshold": 60,
                "org_min_rows": ORG_MIN_ROWS,
            },
            indent=2,
        )
    )
    (out_dir / "model_card.md").write_text(
        f"# Model card: {MODEL_NAME} {VERSION}\n\nIsolationForest(n_estimators=300) per doc type "
        f"({', '.join(ANOMALY_DOC_TYPES)}), trained on synthetic 'normal' feature rows. "
        "Evaluated on held-out normal rows "
        f"plus injected anomalies (amount spikes, vendor z-score outliers, weekend issue, odd due dates, tax ratio, "
        f"round amounts, low OCR confidence, arithmetic residuals).\n\nMean ROC-AUC: {metrics['roc_auc_mean']}\n\n"
        f"Per type: ```{json.dumps(metrics['per_doc_type'], indent=1)}```\n\nLimitations: synthetic distribution only; "
        f"per-org models replace it once an org has >= {ORG_MIN_ROWS} historical rows for the doc type.\n"
    )
    log.info("trained %s: mean AUC %.4f", MODEL_NAME, metrics["roc_auc_mean"])
    return metrics


def _score(bundle: dict[str, Any], x: np.ndarray) -> np.ndarray:
    df = bundle["model"].decision_function(x)
    z = -bundle["k"] * (df - bundle["c"])
    return np.asarray(100.0 / (1.0 + np.exp(-np.clip(z, -50, 50))))


def _global_snapshot() -> tuple[str, dict[str, dict[str, Any]]]:
    global _GLOBAL
    with _LOCK:
        if _GLOBAL is None:
            d = artefact_dir()
            if not all((d / f"{t}.joblib").exists() for t in ANOMALY_DOC_TYPES):
                if d.name != VERSION:
                    raise ValueError(f"active anomaly version {d.name} has no artefact at {d}")
                log.warning("anomaly artefacts missing at %s; training on synthetic data now", d)
                train(d)
            _GLOBAL = (d.name, _load_bundles(d))
        return _GLOBAL


def _global() -> dict[str, dict[str, Any]]:
    return _global_snapshot()[1]


def _org_bundle(doc_type: str, rows: list[dict[str, Any]]) -> tuple[dict[str, Any], str] | None:
    usable = [r for r in rows if all(k in r for k in FEATURES[doc_type][:3])]
    if len(usable) < ORG_MIN_ROWS:
        return None
    x = np.array([vectorize(doc_type, r) for r in usable], dtype=np.float64)
    key = doc_type + ":" + hashlib.sha256(x.tobytes()).hexdigest()[:16]
    with _LOCK:
        if key in _ORG_CACHE:
            _ORG_CACHE.move_to_end(key)
            return _ORG_CACHE[key], f"org-n{len(usable)}"
    bundle = _fit(x)
    with _LOCK:
        _ORG_CACHE[key] = bundle
        while len(_ORG_CACHE) > 32:
            _ORG_CACHE.popitem(last=False)
    return bundle, f"org-n{len(usable)}"


def score(
    doc_type: str, features: dict[str, float], history_rows: list[dict[str, Any]] | None = None
) -> tuple[float, list[tuple[str, float, float]], str] | None:
    """Return (score 0..100, top-3 [(feature, value, z)], model_version) or None if no model for doc_type."""
    if doc_type not in FEATURES:
        return None
    org = _org_bundle(doc_type, history_rows) if history_rows else None
    if org is not None:
        bundle, version = org
    else:
        gver, bundles = _global_snapshot()
        bundle, version = bundles[doc_type], f"global-{gver}"
    x = np.array([vectorize(doc_type, features)], dtype=np.float64)
    s = float(_score(bundle, x)[0])
    z = (x[0] - bundle["mean"]) / bundle["std"]
    names = FEATURES[doc_type]
    top = sorted(range(len(names)), key=lambda i: -abs(z[i]))[:3]
    return round(s, 2), [(names[i], round(float(x[0][i]), 4), round(float(z[i]), 2)) for i in top], version
