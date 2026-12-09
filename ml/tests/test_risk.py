from __future__ import annotations

import json
from typing import Any

import pytest

from intellidoc_ml.contracts import RISK_LEVELS, DocumentText, FieldResult, RiskContext
from intellidoc_ml.risk import anomaly
from intellidoc_ml.risk.rules.engine import EvalContext, evaluate, validate_rule
from intellidoc_ml.risk.scorer import level_for
from intellidoc_ml.risk.text_risk_model import segment_clauses
from tests.conftest import FakeHistory

TODAY = {"today": "2026-12-08"}


def _ctx(
    svc: Any, docs: dict[str, DocumentText], name: str, history: Any, settings: dict[str, Any] | None = None
) -> RiskContext:
    text = docs[name]
    c = svc.classify(text)
    ents = svc.extract_entities(text)
    fields = {f.key: f for f in svc.extract_fields(c.doc_type, text, ents)}
    return RiskContext(c.doc_type, text, fields, tuple(ents), history, {**TODAY, **(settings or {})})


def _codes(result: Any) -> set[str]:
    return {f.code for f in result.findings}


# ---------------------------------------------------------------------------- DSL
def test_every_default_rule_is_valid(svc: Any) -> None:
    rules = svc.default_risk_rules()
    assert len(rules) >= 14
    for r in rules:
        assert validate_rule(r["definition"]) == [], r["code"]
        assert svc.validate_rule(r["definition"]) == [], r["code"]
        assert {"code", "name", "category", "applies_to", "severity", "weight", "definition"} <= set(r)
        assert r["severity"] in RISK_LEVELS
    codes = {r["code"] for r in rules}
    assert {
        "INV_TOTAL_MISMATCH",
        "INV_DUP_NUMBER",
        "INV_DUP_CONTENT",
        "INV_BANK_CHANGED",
        "INV_ROUND_AMOUNT",
        "INV_FUTURE_DATE",
        "INV_DUE_BEFORE_ISSUE",
        "CTR_AUTO_RENEWAL",
        "CTR_UNLIMITED_LIABILITY",
        "CTR_MISSING_TERMINATION",
        "BANK_BALANCE_INCONSISTENT",
        "ID_EXPIRED",
        "PII_EXPOSURE",
        "OCR_LOW_CONFIDENCE",
    } <= codes
    json.dumps(rules)  # serialisable for the risk_rules table


@pytest.mark.parametrize(
    "definition,needle",
    [
        ("nope", "must be an object"),
        ({"all": [{"field": "x", "op": "bogus"}]}, "unknown or missing op"),
        ({"all": [{"field": "x", "op": "gt"}]}, "requires 'value'"),
        ({"all": [{"expr": {"__import__": "os"}, "op": "exists"}]}, "unknown function"),
        ({"all": [{"expr": {"var": "text"}, "op": "regex", "value": "("}]}, "invalid regex"),
        ({"all": [{"expr": {"lookup_history": {"fn": "delete_everything"}}, "op": "exists"}]}, "lookup_history.fn"),
        ({"any": [], "evidence": "x"}, "non-empty list"),
    ],
)
def test_validate_rule_errors(definition: Any, needle: str) -> None:
    errs = validate_rule(definition)
    assert errs and any(needle in e for e in errs)


def test_engine_operators() -> None:
    ctx = EvalContext(
        fields={"a": 10.0, "b": 2.5, "d1": "2026-01-01", "d2": "2026-03-01", "s": "Hello World"},
        variables={"today": "2026-02-01"},
        text="This shall automatically renew.",
    )
    t = lambda d: evaluate(d, ctx)  # noqa: E731
    assert t({"all": [{"expr": {"sum": ["a", "b"]}, "op": "eq", "value": 12.5}]})
    assert t({"all": [{"expr": {"abs_diff": ["a", "b"]}, "op": "gt", "value": 7}]})
    assert t({"all": [{"expr": {"mod": ["a", 5]}, "op": "eq", "value": 0}]})
    assert t({"all": [{"field": "d1", "op": "date_before", "value": "today"}]})
    assert t({"all": [{"field": "d1", "op": "days_between", "value": {"to": {"field": "d2"}, "min": 50, "max": 60}}]})
    assert t({"not": {"field": "missing_key", "op": "exists"}})
    assert t({"any": [{"field": "s", "op": "contains_any", "value": ["world"]}]})
    assert t({"all": [{"field": "s", "op": "in", "value": ["hello world"]}]})
    assert t({"all": [{"expr": {"var": "text"}, "op": "regex", "value": "automatically\\s+renew"}]})
    assert ctx.matches  # regex evidence recorded
    assert not t({"all": [{"field": "a", "op": "lt", "value": "not-a-number"}]})


# ---------------------------------------------------------------------------- default rules on samples
def test_clean_invoice_is_low(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    r = svc.assess_risk(_ctx(svc, docs, "01_invoice_clean.pdf", empty_history), svc.default_risk_rules())
    assert r.level == "low" and not [f for f in r.findings if f.source == "rule"]
    assert 0 <= r.score < 30
    assert set(r.component_scores) == {"rules", "anomaly", "text_model"}


def test_mismatch_and_round_amount(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    r = svc.assess_risk(_ctx(svc, docs, "02_invoice_total_mismatch.pdf", empty_history), svc.default_risk_rules())
    assert {"INV_TOTAL_MISMATCH", "INV_ROUND_AMOUNT"} <= _codes(r)
    mm = next(f for f in r.findings if f.code == "INV_TOTAL_MISMATCH")
    assert mm.severity == "high" and {e.get("field_key") for e in mm.evidence} >= {"subtotal", "invoice_total"}
    assert all(e["bbox"] is not None for e in mm.evidence)
    assert "5,000.00" in mm.explanation
    assert r.score >= 60 and r.level in ("high", "critical")


def test_duplicate_number_and_bank_change(svc: Any, docs: dict[str, DocumentText]) -> None:
    hist = FakeHistory(
        fields={"invoice_number": [("doc-01", "INV-2026-0042")]},
        vendor_ibans={"Northwind Supplies Ltd": {"GB82WEST12345698765432"}},
    )
    r = svc.assess_risk(_ctx(svc, docs, "03_invoice_duplicate_number.pdf", hist), svc.default_risk_rules())
    assert {"INV_DUP_NUMBER", "INV_BANK_CHANGED"} <= _codes(r)
    dup = next(f for f in r.findings if f.code == "INV_DUP_NUMBER")
    assert any(e.get("related_document_id") == "doc-01" for e in dup.evidence)
    assert r.level == "critical" and r.score >= 85  # critical finding forces the floor


def test_same_iban_does_not_fire(svc: Any, docs: dict[str, DocumentText]) -> None:
    hist = FakeHistory(vendor_ibans={"Northwind Supplies Ltd": {"GB82 WEST 1234 5698 7654 32"}})
    r = svc.assess_risk(_ctx(svc, docs, "01_invoice_clean.pdf", hist), svc.default_risk_rules())
    assert "INV_BANK_CHANGED" not in _codes(r)


def test_near_duplicate_content(svc: Any, docs: dict[str, DocumentText]) -> None:
    hist = FakeHistory(near_dups=[("doc-x", 0.99)])
    r = svc.assess_risk(_ctx(svc, docs, "01_invoice_clean.pdf", hist), svc.default_risk_rules())
    assert "INV_DUP_CONTENT" in _codes(r)


def test_contract_rules_and_text_model(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    r = svc.assess_risk(_ctx(svc, docs, "04_contract_auto_renewal.pdf", empty_history), svc.default_risk_rules())
    codes = _codes(r)
    assert {"CTR_AUTO_RENEWAL", "CTR_UNLIMITED_LIABILITY"} <= codes
    assert "CTR_MISSING_TERMINATION" not in codes
    assert {"CLAUSE_UNLIMITED_LIABILITY", "CLAUSE_AUTO_RENEWAL"} <= codes
    assert r.component_scores["text_model"] > 50
    ctr = next(f for f in r.findings if f.code == "CTR_UNLIMITED_LIABILITY")
    assert ctr.evidence and "unlimited" in ctr.evidence[0]["text"].lower() and ctr.evidence[0]["bbox"] is not None
    assert r.level in ("high", "critical")
    assert "text_model" in r.model_versions


def test_governing_law_org_setting(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    rules = svc.default_risk_rules()
    r1 = svc.assess_risk(
        _ctx(
            svc, docs, "04_contract_auto_renewal.pdf", empty_history, {"allowed_jurisdictions": ["England and Wales"]}
        ),
        rules,
    )
    r2 = svc.assess_risk(
        _ctx(svc, docs, "04_contract_auto_renewal.pdf", empty_history, {"allowed_jurisdictions": ["New York"]}), rules
    )
    assert "CTR_GOVERNING_LAW_FOREIGN" in _codes(r1) and "CTR_GOVERNING_LAW_FOREIGN" not in _codes(r2)


def test_bank_statement_consistent_and_tampered(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    ctx = _ctx(svc, docs, "05_bank_statement.pdf", empty_history)
    assert "BANK_BALANCE_INCONSISTENT" not in _codes(svc.assess_risk(ctx, svc.default_risk_rules()))
    fields = dict(ctx.fields)
    cb = fields["closing_balance"]
    fields["closing_balance"] = FieldResult(cb.key, 19999.0, cb.value_type, cb.page_number, cb.bbox, cb.confidence)
    tampered = RiskContext(ctx.doc_type, ctx.text, fields, ctx.entities, ctx.history, ctx.org_settings)
    assert "BANK_BALANCE_INCONSISTENT" in _codes(svc.assess_risk(tampered, svc.default_risk_rules()))


def test_id_expired(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    r = svc.assess_risk(_ctx(svc, docs, "11_id_card_expired.pdf", empty_history), svc.default_risk_rules())
    assert "ID_EXPIRED" in _codes(r) and r.level == "high"


def test_pii_exposure_and_ocr_quality(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    from intellidoc_ml.contracts import OCRBlock, OCRLine, PageOCR

    line = OCRLine("Card number 4111 1111 1111 1111 SSN 123-45-6789", (0.1, 0.1, 0.9, 0.12), 0.4)
    doc = DocumentText((PageOCR(1, line.text, (OCRBlock("text", line.bbox, (line,)),), 0.4, "paddleocr"),))
    ents = svc.extract_entities(doc)
    ctx = RiskContext("other", doc, {}, tuple(ents), empty_history, TODAY)
    codes = _codes(svc.assess_risk(ctx, svc.default_risk_rules()))
    assert {"PII_EXPOSURE", "OCR_LOW_CONFIDENCE"} <= codes


def test_disabled_and_custom_rules(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    ctx = _ctx(svc, docs, "01_invoice_clean.pdf", empty_history)
    custom = [
        {
            "code": "BIG_INVOICE",
            "name": "Large invoice",
            "category": "financial",
            "applies_to": ["invoice"],
            "severity": "low",
            "weight": 1.0,
            "definition": {
                "all": [{"field": "invoice_total", "op": "gt", "value": 1000}],
                "evidence": ["invoice_total"],
                "message": "Total {invoice_total} > 1000",
            },
        },
        {
            "code": "OFF",
            "name": "off",
            "category": "financial",
            "applies_to": ["*"],
            "severity": "critical",
            "weight": 1.0,
            "enabled": False,
            "definition": {"all": [{"field": "invoice_total", "op": "exists"}]},
        },
        {
            "code": "BROKEN",
            "name": "broken",
            "category": "x",
            "applies_to": ["*"],
            "severity": "high",
            "weight": 1.0,
            "definition": {"all": [{"field": "x", "op": "nope"}]},
        },
    ]
    r = svc.assess_risk(ctx, custom)
    assert _codes(r) & {"BIG_INVOICE", "OFF", "BROKEN"} == {"BIG_INVOICE"}
    assert next(f for f in r.findings if f.code == "BIG_INVOICE").explanation == "Total 2,180.64 > 1000"


def test_determinism(svc: Any, docs: dict[str, DocumentText], empty_history: Any) -> None:
    ctx = _ctx(svc, docs, "02_invoice_total_mismatch.pdf", empty_history)
    a = svc.assess_risk(ctx, svc.default_risk_rules())
    b = svc.assess_risk(ctx, svc.default_risk_rules())
    assert a == b


# ---------------------------------------------------------------------------- anomaly + fusion
def test_anomaly_metrics_and_scores() -> None:
    m = json.loads((anomaly.artefact_dir() / "metrics.json").read_text())
    assert m["roc_auc_mean"] >= 0.85
    normal = {
        "log_amount": 7.5,
        "vendor_z": 0.2,
        "is_weekend": 0,
        "days_to_due": 30,
        "n_line_items": 4,
        "tax_ratio": 0.1,
        "round_flag": 0,
        "ocr_confidence": 0.98,
        "arithmetic_residual": 0,
        "items_residual": 0,
    }
    weird = dict(normal, log_amount=12.5, vendor_z=7.0, days_to_due=-20, tax_ratio=0.6, arithmetic_residual=0.3)
    s_norm = anomaly.score("invoice", normal)
    s_weird = anomaly.score("invoice", weird)
    assert s_norm is not None and s_weird is not None
    assert s_norm[0] < 40 < 60 < s_weird[0]
    assert s_weird[1][0][0] in {"vendor_z", "log_amount", "tax_ratio", "arithmetic_residual", "days_to_due"}
    assert anomaly.score("letter", normal) is None


def test_org_model_used_with_history() -> None:
    from intellidoc_ml.risk.features import FEATURES
    from intellidoc_ml.synth.numeric import generate

    x, _ = generate("invoice", 80, 0, seed=3)
    rows = [dict(zip(FEATURES["invoice"], map(float, r), strict=True)) for r in x]
    res = anomaly.score("invoice", rows[0], rows)
    assert res is not None and res[2] == "org-n80"


def test_vendor_outlier(svc: Any, docs: dict[str, DocumentText]) -> None:
    hist = FakeHistory(vendor_stats={"Northwind Supplies Ltd": {"mean": 300.0, "std": 50.0, "n": 40}})
    r = svc.assess_risk(_ctx(svc, docs, "01_invoice_clean.pdf", hist), svc.default_risk_rules())
    assert "VENDOR_AMOUNT_OUTLIER" in _codes(r)


def test_levels_and_segmentation() -> None:
    assert [level_for(s) for s in (0, 29.9, 30, 59.9, 60, 84.9, 85, 100)] == [
        "low",
        "low",
        "medium",
        "medium",
        "high",
        "high",
        "critical",
        "critical",
    ]
    segs = segment_clauses(
        "1. Term\nThis Agreement shall commence today and continue for one year. Fees are payable "
        "within thirty days of the invoice date."
    )
    assert len(segs) == 2
