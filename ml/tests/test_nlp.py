from __future__ import annotations

from typing import Any

import pytest

from intellidoc_ml.contracts import DocumentText
from intellidoc_ml.nlp.normalize import parse_amount, parse_date, parse_money
from intellidoc_ml.nlp.patterns import find_rule_entities
from intellidoc_ml.nlp.validators import gstin_valid, iban_valid, luhn_valid


def test_validators() -> None:
    assert iban_valid("GB82 WEST 1234 5698 7654 32")
    assert not iban_valid("GB82 WEST 1234 5698 7654 33")
    assert luhn_valid("4111 1111 1111 1111")
    assert not luhn_valid("4111 1111 1111 1112")
    assert gstin_valid("27AAPFU0939F1ZV")
    assert not gstin_valid("27AAPFU0939F1ZX")


@pytest.mark.parametrize(
    "raw,iso",
    [
        ("November 3, 2026", "2026-11-03"),
        ("2026-10-02", "2026-10-02"),
        ("11/28/2026", "2026-11-28"),
        ("28/11/2026", "2026-11-28"),
        ("03.04.2025", "2025-04-03"),
        ("5 Jan 2024", "2024-01-05"),
    ],
)
def test_dates(raw: str, iso: str) -> None:
    assert parse_date(raw) == iso


def test_money() -> None:
    assert parse_amount("1,982.40") == 1982.40
    assert parse_amount("1.234,56") == 1234.56
    assert parse_amount("(120.00)") == -120.0
    assert parse_money("USD 7,850.00") == (7850.0, "USD")
    assert parse_money("€12") == (12.0, "EUR")


def test_rule_entities_validation() -> None:
    text = (
        "Pay to IBAN GB82 WEST 1234 5698 7654 32 (bad: GB82 WEST 1234 5698 7654 33). Card 4111 1111 1111 1111, "
        "SSN 123-45-6789, email a.b@x.example, call +1 (415) 555-0142. SWIFT: WESTGB2L. PAN ABCPE1234F"
    )
    labels = {(m.label, m.normalized) for m in find_rule_entities(text)}
    assert ("IBAN", "GB82WEST12345698765432") in labels
    assert not any(n == "GB82WEST12345698765433" for _, n in labels)
    assert ("CARD", "4111111111111111") in labels
    assert ("SSN", "123456789") in labels
    assert ("EMAIL", "a.b@x.example") in labels
    assert ("SWIFT", "WESTGB2L") in labels
    assert ("PAN", "ABCPE1234F") in labels
    assert any(lbl == "PHONE" for lbl, _ in labels)


def test_no_phone_false_positive_in_table_rows() -> None:
    assert not [m for m in find_rule_entities("Hi-vis vests  40  9.75  390.00") if m.label == "PHONE"]


def test_entities_on_invoice(svc: Any, docs: dict[str, DocumentText]) -> None:
    ents = svc.extract_entities(docs["01_invoice_clean.pdf"])
    by = {(e.label, e.normalized) for e in ents}
    assert ("IBAN", "GB82WEST12345698765432") in by
    assert ("INVOICE_NO", "INV-2026-0042") in by
    assert ("DATE", "2026-11-03") in by
    assert ("EMAIL", "billing@northwind-supplies.co.uk") in by
    page_text = docs["01_invoice_clean.pdf"].pages[0].text
    for e in ents:
        assert page_text[e.char_start : e.char_end] == e.text
        assert e.bbox is not None and all(0 <= v <= 1 for v in e.bbox)
    iban = next(e for e in ents if e.label == "IBAN")
    assert iban.is_pii and iban.source == "rule"
    assert any(e.source == "spacy" and e.label == "ORG" for e in ents)


def test_entities_on_scanned_invoice(svc: Any, docs: dict[str, DocumentText]) -> None:
    ents = svc.extract_entities(docs["07_invoice_scanned.jpg"])
    assert any(e.label == "IBAN" and e.normalized == "NL91ABNA0417164300" for e in ents)
    assert any(e.label == "PHONE" for e in ents)


def test_pii_flags_claim(svc: Any, docs: dict[str, DocumentText]) -> None:
    ents = svc.extract_entities(docs["10_insurance_claim.pdf"])
    pii = {e.label for e in ents if e.is_pii}
    assert {"PERSON", "EMAIL", "PHONE"} <= pii
    assert any(e.label == "POLICY_NO" and e.normalized == "POL-HO-4471920" for e in ents)
