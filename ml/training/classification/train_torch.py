"""Train the v2 (PyTorch MLP over MiniLM chunk embeddings + layout features) document classifier.

Usage:  ml/.venv/Scripts/python ml/training/classification/train_torch.py
Writes: <ML_DATA_DIR>/models/doc-classifier/2.0.0/{model.pt, metrics.json, config.json, model_card.md}
        and <ML_DATA_DIR>/models/doc-classifier/ACTIVE (v2 only if it is >= v1 on macro-F1 AND ECE).
"""

from __future__ import annotations

import json
import logging

from intellidoc_ml.classification.torch_model import MODEL_NAME, VERSION, train
from intellidoc_ml.config import get_settings


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    out = get_settings().models_dir / MODEL_NAME / VERSION
    m = train(out)
    print(json.dumps({"artefact": str(out), "comparison": m["comparison_vs_v1_same_split"],
                      "default_active_version": m["default_active_version"], "temperature": m["temperature"],
                      "train_seconds": m["train_seconds"]}, indent=2))  # fmt: skip


if __name__ == "__main__":
    main()
