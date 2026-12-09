"""Train the global IsolationForest anomaly models (invoice, purchase_order, bank_statement).

Usage:  ml/.venv/Scripts/python ml/training/risk/train_anomaly.py
Writes: <ML_DATA_DIR>/models/anomaly-iforest/<version>/{<doc_type>.joblib, metrics.json, config.json, model_card.md}
"""

from __future__ import annotations

import json
import logging

from intellidoc_ml.risk.anomaly import VERSION, artefact_dir, train


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    m = train(artefact_dir(VERSION))
    print(
        json.dumps(
            {
                "artefact": str(artefact_dir(VERSION)),
                "roc_auc_mean": m["roc_auc_mean"],
                **{
                    k: {kk: v[kk] for kk in ("roc_auc", "precision_at_60", "recall_at_60", "normal_score_p95")}
                    for k, v in m["per_doc_type"].items()
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
