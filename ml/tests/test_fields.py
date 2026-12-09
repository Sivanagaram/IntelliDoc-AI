from __future__ import annotations

from typing import Any

import pytest

from intellidoc_ml.contracts import DOC_TYPES, DocumentText, FieldResult


def _fields(svc: Any, docs: dict[str, DocumentText], name: str, doc_type: str) -> dict[str, FieldResult]:
    text = docs[name]
    res = svc.extract_fields(doc_type, text, svc.extract_entities(text))
    schema_keys = [s.key for s in svc.field_schemas()[doc_type]]
    assert [r.key for r in res] == schema_keys
    return {r.key: r for r in res}


def test_schemas_cover_all_types(svc: Any) -> None:
    schemas = svc.field_schemas()
    assert set(schemas) == set(DOC_TYPES)
    for fs in schemas.values():
        assert all(s.type in {"string", "number", "date", "money", "line_items"} for s in fs)


@pytest.mark.parametrize("name", ["01_invoice_clean.pdf", "07_invoice_scanned.jpg"])
def test_invoice_fields(svc: Any, docs: dict[str, DocumentText], name: str) -> None:
    f = _fields(svc, docs, name, "invoice")
    exp = {
        "01_invoice_clean.pdf": ("INV-2026-0042", "2026-11-03", 1982.40, 198.24, 2180.64, 4, "Northwind Supplies Ltd"),
        "07_invoice_scanned.jpg": (
            "BB-55107",
            "2026-11-21",
            1276.00,
            89.32,
            1365.32,
            3,
            "Bluebird Office Products Inc.",
        ),
    }[name]
    assert f["invoice_number"].value == exp[0]
    assert f["invoice_date"].value == exp[1]
    assert f["subtotal"].value == pytest.approx(exp[2])
    assert f["tax_amount"].value == pytest.approx(exp[3])
    assert f["invoice_total"].value == pytest.approx(exp[4])
    assert len(f["line_items"].value) == exp[5]
    assert f["vendor_name"].value == exp[6]
    assert f["currency"].value == "USD"
    assert f["invoice_total"].confidence > 0.8 and f["invoice_total"].bbox is not None
    items = f["line_items"].value
    assert sum(i["amount"] for i in items) == pytest.approx(exp[2])


def test_mismatch_invoice_values(svc: Any, docs: dict[str, DocumentText]) -> None:
    f = _fields(svc, docs, "02_invoice_total_mismatch.pdf", "invoice")
    assert (f["subtotal"].value, f["tax_amount"].value, f["invoice_total"].value) == (4200.0, 420.0, 5000.0)


def test_bank_statement_fields(svc: Any, docs: dict[str, DocumentText]) -> None:
    f = _fields(svc, docs, "05_bank_statement.pdf", "bank_statement")
    assert f["opening_balance"].value == pytest.approx(12450.00)
    assert f["closing_balance"].value == pytest.approx(15323.51)
    assert f["statement_period_start"].value == "2026-10-01"
    assert f["statement_period_end"].value == "2026-10-31"
    tx = f["transactions"].value
    assert len(tx) == 8
    assert sum(t["credit"] or 0 for t in tx) == pytest.approx(f["total_credits"].value)


def test_receipt_fields(svc: Any, docs: dict[str, DocumentText]) -> None:
    f = _fields(svc, docs, "06_receipt.pdf", "receipt")
    assert f["total"].value == pytest.approx(24.65)
    assert f["card_last4"].value == "4821" and f["payment_method"].value == "VISA"
    assert f["transaction_date"].value == "2026-11-28"
    assert len(f["line_items"].value) == 4


def test_contract_fields(svc: Any, docs: dict[str, DocumentText]) -> None:
    f = _fields(svc, docs, "04_contract_auto_renewal.pdf", "contract")
    assert f["title"].value == "MASTER SERVICES AGREEMENT"
    assert f["party_b"].value == "Brightline Data Services LLC"
    assert f["effective_date"].value == "2026-01-15"
    assert f["auto_renewal"].value == "yes"
    assert f["renewal_notice_period"].value is None
    assert "New York" in f["governing_law"].value
    assert "unlimited" in f["liability_cap"].value.lower()


def test_other_types(svc: Any, docs: dict[str, DocumentText]) -> None:
    idf = _fields(svc, docs, "11_id_card_expired.pdf", "id_document")
    assert idf["expiry_date"].value == "2025-06-02" and idf["document_number"].value == "D4417290"
    cl = _fields(svc, docs, "10_insurance_claim.pdf", "insurance_claim")
    assert cl["claim_amount"].value == pytest.approx(7850.0) and cl["policy_number"].value == "POL-HO-4471920"
    po = _fields(svc, docs, "09_purchase_order.pdf", "purchase_order")
    assert po["po_number"].value == "PO-78110" and po["total"].value == pytest.approx(2007.14)
    lt = _fields(svc, docs, "08_letter.docx", "letter")
    assert lt["letter_date"].value == "2026-12-01" and "lease renewal" in lt["subject"].value.lower()


def test_missing_fields_have_zero_confidence(svc: Any, docs: dict[str, DocumentText]) -> None:
    f = _fields(svc, docs, "08_letter.docx", "invoice")  # wrong type on purpose
    assert f["invoice_total"].value is None and f["invoice_total"].confidence == 0.0
