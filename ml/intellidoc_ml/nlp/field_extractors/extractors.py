"""Per-doc-type field extractors built on the shared anchor/table machinery."""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from typing import Any

from intellidoc_ml.contracts import DocumentText, EntityResult, FieldResult
from intellidoc_ml.nlp.field_extractors.base import (
    Candidate,
    anchor_candidates,
    best,
    currency_of,
    entity_candidate,
    header_cell_candidate,
    parse_headerless_items,
    parse_table,
    regex_candidate,
    to_result,
)
from intellidoc_ml.nlp.field_extractors.layout_index import LayoutIndex
from intellidoc_ml.nlp.field_extractors.schemas import SPECS, FieldSpec
from intellidoc_ml.nlp.normalize import DATE_PATTERN, parse_date

DOC_KEYWORDS = re.compile(
    r"^\W*(tax\s+|commercial\s+|sales\s+)?(invoice|receipt|purchase\s+order|statement|bill|account\s+statement|"
    r"claim\s+form|agreement)\W*$",
    re.I,
)
Found = dict[str, Candidate | None]


def _anchored(idx: LayoutIndex, specs: Sequence[FieldSpec], found: Found) -> None:
    for spec in specs:
        if spec.anchors and spec.type != "line_items":
            found[spec.key] = best(anchor_candidates(idx, spec))


def _fallback_entity(idx: LayoutIndex, found: Found, key: str, label: str, ftype: str, conf: float = 0.55) -> None:
    if found.get(key) is None:
        found[key] = entity_candidate(idx, label, ftype, conf)


def _boost(found: Found, keys: Sequence[str], amount: float) -> None:
    for k in keys:
        c = found.get(k)
        if c is not None:
            c.confidence = min(0.99, c.confidence + amount)


def _close(a: Any, b: Any, tol: float = 0.011) -> bool:
    return isinstance(a, int | float) and isinstance(b, int | float) and abs(float(a) - float(b)) <= tol


def _items(found: Found, key: str, parsed: tuple[list[dict[str, Any]], Any, int | None, float]) -> None:
    items, bbox, pno, conf = parsed
    found[key] = Candidate(items, pno or 1, bbox, conf) if items else None


def _money_doc(idx: LayoutIndex, specs: Sequence[FieldSpec], found: Found, total_key: str) -> None:
    """Shared logic for invoice/PO: line items, currency and arithmetic consistency boosters."""
    _items(found, "line_items", parse_table(idx, ("description", "quantity", "unit_price", "amount")))
    found["currency"] = currency_of(idx, found.get(total_key))
    sub, tax, tot = (found.get(k) for k in ("subtotal", "tax_amount", total_key))
    items = found.get("line_items")
    if items is not None and sub is not None:
        s = sum(float(it.get("amount") or 0) for it in items.value)
        if _close(s, sub.value, 0.02):
            _boost(found, ["line_items", "subtotal"], 0.06)
    if sub is not None and tot is not None and _close(float(sub.value) + float(tax.value if tax else 0), tot.value):
        _boost(found, ["subtotal", "tax_amount", total_key], 0.06)


def invoice(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    _anchored(idx, specs, found)
    _fallback_entity(idx, found, "invoice_number", "INVOICE_NO", "string", 0.7)
    _fallback_entity(idx, found, "invoice_date", "DATE", "date", 0.45)
    _fallback_entity(idx, found, "iban", "IBAN", "string", 0.9)
    _fallback_entity(idx, found, "swift", "SWIFT", "string", 0.85)
    _fallback_entity(idx, found, "vendor_tax_id", "VAT", "string", 0.8)
    _fallback_entity(idx, found, "po_number", "PO_NO", "string", 0.7)
    if found.get("vendor_name") is None:
        found["vendor_name"] = header_cell_candidate(idx, skip=DOC_KEYWORDS)
    _money_doc(idx, specs, found, "invoice_total")
    return found


def purchase_order(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    _anchored(idx, specs, found)
    _fallback_entity(idx, found, "po_number", "PO_NO", "string", 0.7)
    if found.get("buyer_name") is None:
        found["buyer_name"] = header_cell_candidate(idx, skip=DOC_KEYWORDS)
    _money_doc(idx, specs, found, "total")
    return found


def receipt(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    _anchored(idx, specs, found)
    found["merchant_name"] = header_cell_candidate(idx, conf=0.75, skip=DOC_KEYWORDS)
    _fallback_entity(idx, found, "transaction_date", "DATE", "date", 0.8)
    pay = regex_candidate(
        idx,
        r"\b(VISA|MASTERCARD|MASTER\s*CARD|AMEX|AMERICAN\s+EXPRESS|DISCOVER|DEBIT|CASH|"
        r"APPLE\s*PAY|GOOGLE\s*PAY|PAYPAL)\b",
        1,
        0.85,
    )
    if pay is not None:
        pay.value = str(pay.value).upper()
    found["payment_method"] = pay
    found["card_last4"] = regex_candidate(idx, r"(?:\*{2,}[\s*xX]*|ending\s+(?:in\s+)?|x{4}\s*)(\d{4})\b", 1, 0.85)
    _items(found, "line_items", parse_headerless_items(idx))
    found["currency"] = currency_of(idx, found.get("total"))
    sub, tax, tot = (found.get(k) for k in ("subtotal", "tax_amount", "total"))
    if sub is not None and tot is not None and _close(float(sub.value) + float(tax.value if tax else 0), tot.value):
        _boost(found, ["subtotal", "tax_amount", "total"], 0.06)
    return found


def bank_statement(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    _anchored(idx, specs, found)
    found["bank_name"] = header_cell_candidate(idx, conf=0.75, skip=DOC_KEYWORDS)
    _fallback_entity(idx, found, "iban", "IBAN", "string", 0.9)
    _fallback_entity(idx, found, "account_number", "ACCOUNT_NO", "string", 0.8)
    # Statement period: two dates in the period value
    period = regex_candidate(
        idx, rf"(?:statement\s*period|period)\s*:?\s*(({DATE_PATTERN}).{{1,12}}?({DATE_PATTERN}))", 1, 0.85
    )
    if period is not None:
        dates = re.findall(DATE_PATTERN, str(period.value), re.I)
        if len(dates) >= 2:
            d0, d1 = parse_date(dates[0]), parse_date(dates[1])
            found["statement_period_start"] = Candidate(d0, period.page, period.bbox, period.confidence) if d0 else None
            found["statement_period_end"] = Candidate(d1, period.page, period.bbox, period.confidence) if d1 else None
    _items(found, "transactions", parse_table(idx, ("date", "description", "debit", "credit", "balance")))
    tx = found.get("transactions")
    if tx is not None:
        tx.value = [t for t in tx.value if t.get("debit") is not None or t.get("credit") is not None]
        if not tx.value:
            found["transactions"] = None
            tx = None
    if tx is not None:
        debits = round(sum(float(t.get("debit") or 0) for t in tx.value), 2)
        credits = round(sum(float(t.get("credit") or 0) for t in tx.value), 2)
        for key, val in (("total_debits", debits), ("total_credits", credits)):
            c = found.get(key)
            if c is None:
                found[key] = Candidate(val, tx.page, tx.bbox, 0.6)  # derived from the transaction table
            elif _close(c.value, val, 0.02):
                _boost(found, [key, "transactions"], 0.05)
    found["currency"] = currency_of(idx, found.get("closing_balance"))
    return found


_RENEW = r"(automatically\s+renew\w*|auto[\s-]?renew\w*|renew\w*\s+automatically|evergreen)"


def contract(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    found["title"] = regex_candidate(
        idx,
        r"^\s*([A-Z][A-Za-z &-]{3,80}(?:AGREEMENT|CONTRACT|Agreement|Contract|"
        r"MEMORANDUM[A-Z ]*|Memorandum[A-Za-z ]*))\s*$",
        1,
        0.85,
        flags=re.M,
    )
    parties = idx.regex(r"between\s+(.+?)\s*(?:,|\(|\")[^)]*?\)?\s*,?\s*and\s+(.+?)\s*(?:,\s*an?\s|\(|\")", re.I | re.S)
    if parties is not None:
        m, pno = parties
        for key, g in (("party_a", 1), ("party_b", 2)):
            s, e = m.span(g)
            val = " ".join(m.group(g).split()).strip(" ,.")
            found[key] = Candidate(val, pno, idx.bbox_of(pno, s, e), 0.8) if 2 < len(val) < 120 else None
    found["effective_date"] = best(anchor_candidates(idx, SPECS["contract"][3])) or regex_candidate(
        idx, rf"(?:as\s+of|dated|effective|commenc\w+\s+on)\s+({DATE_PATTERN})", 1, 0.8, "date"
    )
    found["term"] = regex_candidate(
        idx, r"(?:initial\s+term\s+of|term\s+of|continue\s+for)\s+([^.;]{3,60}?)(?:[.;]|\s+thereafter)", 1, 0.75
    )
    renew = idx.regex(_RENEW)
    if renew is not None:
        m, pno = renew
        found["auto_renewal"] = Candidate("yes", pno, idx.bbox_of(pno, m.start(), m.end()), 0.85)
        notice = regex_candidate(
            idx,
            rf"{_RENEW}[^.]{{0,200}}?((?:\w+\s+)?\(?\d+\)?\s+(?:calendar\s+)?(?:days|months)['’]?\s+(?:prior\s+)?"
            r"(?:written\s+)?notice)",
            2,
            0.75,
        )
        found["renewal_notice_period"] = notice
    else:
        found["auto_renewal"] = Candidate("no", 1, None, 0.6)
    found["termination_notice"] = regex_candidate(
        idx,
        r"((?:either|any)\s+party\s+may\s+terminate[^.]{0,200}\.|"
        r"may\s+be\s+terminated[^.]{0,200}\.)",
        1,
        0.75,
    )
    found["liability_cap"] = regex_candidate(
        idx,
        r"((?:liability|indemnif\w+)[^.]{0,160}?(?:unlimited|without\s+limit\w*|shall\s+not\s+exceed[^.]{0,80}|"
        r"exceed[^.]{0,80}|capped[^.]{0,60}))",
        1,
        0.75,
    )
    found["governing_law"] = regex_candidate(
        idx,
        r"governed\s+by\s+(?:and\s+construed\s+in\s+accordance\s+with\s+)?"
        r"the\s+laws?\s+of\s+(?:the\s+)?([^.;]{2,60})",
        1,
        0.85,
    )
    found["contract_value"] = regex_candidate(
        idx,
        r"(?:fee|value|price|consideration)[^.]{0,60}?((?:USD|EUR|GBP|INR|\$|€|£)\s?"
        r"\d[\d,]*(?:\.\d{2})?)",
        1,
        0.7,
        "money",
    )
    return found


def id_document(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    _anchored(idx, specs, found)
    _fallback_entity(idx, found, "document_number", "ID_NO", "string", 0.7)
    _fallback_entity(idx, found, "full_name", "PERSON", "string", 0.5)
    found["document_type"] = regex_candidate(
        idx,
        r"\b(DRIVER'?S?\s+LICEN[CS]E|PASSPORT|NATIONAL\s+IDENTITY\s+CARD|"
        r"IDENTITY\s+CARD|ID\s+CARD|RESIDENCE\s+PERMIT|VOTER\s+ID|STATE\s+ID)\b",
        1,
        0.85,
    )
    if found.get("document_type") is not None:
        found["document_type"].value = str(found["document_type"].value).lower().replace("'", "")  # type: ignore[union-attr]
    return found


def insurance_claim(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    _anchored(idx, [s for s in specs if s.key != "description"], found)
    _fallback_entity(idx, found, "claim_number", "CLAIM_NO", "string", 0.7)
    _fallback_entity(idx, found, "policy_number", "POLICY_NO", "string", 0.7)
    found["currency"] = currency_of(idx, found.get("claim_amount"))
    desc_spec = next(s for s in specs if s.key == "description")
    rx = re.compile(rf"^\W*(?:{'|'.join(desc_spec.anchors)})\W*$", re.I)
    for pno, ri, row in idx.all_rows():
        if rx.match(row.text):
            below = idx.rows_below(pno, ri, max_rows=8)
            if below:
                text = " ".join(r.text for r in below)
                found["description"] = Candidate(
                    " ".join(text.split()),
                    pno,
                    idx.bbox_of(pno, below[0].cells[0].start, below[-1].cells[-1].end),
                    0.75,
                )
            break
    return found


def letter(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    _anchored(idx, specs, found)
    found["letter_date"] = entity_candidate(idx, "DATE", "date", 0.8)
    found["sender"] = header_cell_candidate(idx, conf=0.65)
    persons = [e for e in idx.entities if e.label == "PERSON" and len((e.normalized or e.text).split()) >= 2]
    if persons:
        first, last = persons[0], persons[-1]
        found["recipient"] = Candidate(first.normalized or first.text, first.page_number, first.bbox, 0.55)
        found["signatory"] = Candidate(last.normalized or last.text, last.page_number, last.bbox, 0.55)
    return found


def other(idx: LayoutIndex, specs: Sequence[FieldSpec]) -> Found:
    found: Found = {}
    _anchored(idx, specs, found)
    found["title"] = header_cell_candidate(idx, conf=0.5)
    found["document_date"] = entity_candidate(idx, "DATE", "date", 0.6)
    found["organization"] = entity_candidate(idx, "ORG", "string", 0.5)
    return found


EXTRACTORS: dict[str, Callable[[LayoutIndex, Sequence[FieldSpec]], Found]] = {
    "invoice": invoice,
    "purchase_order": purchase_order,
    "receipt": receipt,
    "bank_statement": bank_statement,
    "contract": contract,
    "id_document": id_document,
    "insurance_claim": insurance_claim,
    "letter": letter,
    "other": other,
}


def extract_fields(doc_type: str, text: DocumentText, entities: Sequence[EntityResult]) -> list[FieldResult]:
    dt = doc_type if doc_type in SPECS else "other"
    specs = SPECS[dt]
    idx = LayoutIndex(text, tuple(entities))
    found = EXTRACTORS[dt](idx, specs)
    return [to_result(spec, found.get(spec.key)) for spec in specs]
