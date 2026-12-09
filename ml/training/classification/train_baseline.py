"""Train the v1 TF-IDF + calibrated LogisticRegression document classifier.

Usage:  ml/.venv/Scripts/python ml/training/classification/train_baseline.py [--n-per-class 450] [--seed 13]
Writes: <ML_DATA_DIR>/models/doc-classifier/<version>/{model.joblib, metrics.json, config.json, model_card.md}
"""

from __future__ import annotations

import argparse
import json
import logging

from intellidoc_ml.classification.sklearn_baseline import MODEL_NAME, VERSION, train
from intellidoc_ml.config import get_settings


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n-per-class", type=int, default=450)
    ap.add_argument("--seed", type=int, default=13)
    ap.add_argument("--version", default=VERSION)
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO)
    out = get_settings().models_dir / MODEL_NAME / args.version
    m = train(out, n_per_class=args.n_per_class, seed=args.seed)
    summary = {
        k: m[k]
        for k in (
            "macro_f1",
            "accuracy",
            "ece",
            "macro_f1_heavy_noise_fresh_seed",
            "n_train",
            "n_test",
            "train_seconds",
        )
    }
    print(json.dumps({"artefact": str(out), **summary}, indent=2))


if __name__ == "__main__":
    main()
