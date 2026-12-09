"""Train the clause-risk multi-label MLP head over frozen sentence embeddings.

Usage:  ml/.venv/Scripts/python ml/training/risk/train_text_risk.py
Writes: <ML_DATA_DIR>/models/clause-risk/<version>/{head.pt, thresholds.json, metrics.json, config.json, model_card.md}
"""

from __future__ import annotations

import json
import logging

from intellidoc_ml.risk.text_risk_model import VERSION, artefact_dir, train


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    m = train(artefact_dir(VERSION))
    print(
        json.dumps(
            {
                "artefact": str(artefact_dir(VERSION)),
                "macro_f1": m["macro_f1"],
                "micro_f1": m["micro_f1"],
                "per_label": m["per_label"],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
