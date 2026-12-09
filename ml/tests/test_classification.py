from __future__ import annotations

import json
from typing import Any

import pytest

from intellidoc_ml.classification.predictor import artefact_dir
from intellidoc_ml.contracts import DOC_TYPES, DocumentText, PageOCR

EXPECTED = {
    "01_invoice_clean.pdf": "invoice",
    "02_invoice_total_mismatch.pdf": "invoice",
    "03_invoice_duplicate_number.pdf": "invoice",
    "04_contract_auto_renewal.pdf": "contract",
    "05_bank_statement.pdf": "bank_statement",
    "06_receipt.pdf": "receipt",
    "07_invoice_scanned.jpg": "invoice",
    "08_letter.docx": "letter",
    "09_purchase_order.pdf": "purchase_order",
    "10_insurance_claim.pdf": "insurance_claim",
    "11_id_card_expired.pdf": "id_document",
}


@pytest.mark.parametrize("name,expected", sorted(EXPECTED.items()))
def test_samples_classified(svc: Any, docs: dict[str, DocumentText], name: str, expected: str) -> None:
    r = svc.classify(docs[name])
    assert r.doc_type == expected
    assert set(r.probabilities) == set(DOC_TYPES)
    assert abs(sum(r.probabilities.values()) - 1) < 1e-4
    assert r.confidence == pytest.approx(r.probabilities[r.doc_type], abs=1e-4)
    assert r.model_name == "doc-classifier"


def test_metrics_artefact() -> None:
    m = json.loads((artefact_dir() / "metrics.json").read_text())
    assert m["macro_f1"] >= 0.9 and m["ece"] < 0.1
    assert set(DOC_TYPES) <= set(m["per_class"])


def test_empty_text_is_other(svc: Any) -> None:
    r = svc.classify(DocumentText((PageOCR(1, "", (), 0.0, "native"),)))
    assert r.doc_type == "other" and r.confidence == 0.0
