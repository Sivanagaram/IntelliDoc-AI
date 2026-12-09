"""Numeric feature vectors for the anomaly detector (per doc type).

The backend should persist ``extract_features(...)`` for every processed document (e.g. as JSON next to the
risk assessment) and return those rows from ``HistoryLookup.numeric_history(doc_type)``. Once an org has
>= 50 rows for a doc type, an org-specific IsolationForest is fitted on them.
"""

from __future__ import annotations

import datetime as dt
import math
from typing import Any

from intellidoc_ml.contracts import FieldResult

ANOMALY_DOC_TYPES = ("invoice", "purchase_order", "bank_statement")

INVOICE_FEATURES = [
    "log_amount",
    "vendor_z",
    "is_weekend",
    "days_to_due",
    "n_line_items",
    "tax_ratio",
    "round_flag",
    "ocr_confidence",
    "arithmetic_residual",
    "items_residual",
]
BANK_FEATURES = [
    "log_opening",
    "log_closing",
    "n_tx",
    "log_credits",
    "log_debits",
    "balance_residual",
    "max_tx_ratio",
    "negative_balance",
    "ocr_confidence",
]
FEATURES: dict[str, list[str]] = {
    "invoice": INVOICE_FEATURES,
    "purchase_order": INVOICE_FEATURES,
    "bank_statement": BANK_FEATURES,
}
DEFAULTS = {"days_to_due": 30.0}


def _v(fields: dict[str, Any], key: str) -> Any:
    f = fields.get(key)
    if isinstance(f, FieldResult):
        return f.value
    return f


def _num(x: Any) -> float | None:
    if isinstance(x, bool):
        return None
    if isinstance(x, int | float) and math.isfinite(float(x)):
        return float(x)
    return None


def _date(x: Any) -> dt.date | None:
    if isinstance(x, str):
        try:
            return dt.date.fromisoformat(x[:10])
        except ValueError:
            return None
    return None


def _slog(x: float | None) -> float:
    return math.log1p(abs(x)) * (1 if (x or 0) >= 0 else -1) if x is not None else 0.0


def extract_features(
    doc_type: str, fields: dict[str, Any], ocr_confidence: float, vendor_stats: dict[str, float] | None = None
) -> dict[str, float] | None:
    """Return the feature dict for ``doc_type`` or None if the type has no anomaly model."""
    if doc_type in ("invoice", "purchase_order"):
        total_key = "invoice_total" if doc_type == "invoice" else "total"
        total = _num(_v(fields, total_key))
        if total is None:
            return None
        sub = _num(_v(fields, "subtotal"))
        tax = _num(_v(fields, "tax_amount"))
        items = _v(fields, "line_items") or []
        issue = _date(_v(fields, "invoice_date" if doc_type == "invoice" else "order_date"))
        due = _date(_v(fields, "due_date" if doc_type == "invoice" else "delivery_date"))
        z = 0.0
        if vendor_stats and vendor_stats.get("n", 0) >= 3 and vendor_stats.get("std", 0) > 0:
            z = (total - float(vendor_stats["mean"])) / float(vendor_stats["std"])
        items_sum = sum(float(i.get("amount") or 0) for i in items if isinstance(i, dict))
        return {
            "log_amount": math.log1p(max(total, 0.0)),
            "vendor_z": max(-10.0, min(10.0, z)),
            "is_weekend": 1.0 if issue is not None and issue.weekday() >= 5 else 0.0,
            "days_to_due": float(max(-90, min(365, (due - issue).days))) if issue and due else DEFAULTS["days_to_due"],
            "n_line_items": float(len(items)),
            "tax_ratio": (tax / sub) if (tax is not None and sub) else 0.0,
            "round_flag": 1.0 if total >= 100 and abs(total % 100) < 1e-6 else 0.0,
            "ocr_confidence": float(ocr_confidence),
            "arithmetic_residual": min(1.0, abs((sub or total) + (tax or 0.0) - total) / max(total, 1.0))
            if sub
            else 0.0,
            "items_residual": min(1.0, abs(items_sum - sub) / max(sub, 1.0)) if (items and sub) else 0.0,
        }
    if doc_type == "bank_statement":
        op, cl = _num(_v(fields, "opening_balance")), _num(_v(fields, "closing_balance"))
        if op is None or cl is None:
            return None
        cr, db = _num(_v(fields, "total_credits")) or 0.0, _num(_v(fields, "total_debits")) or 0.0
        txs = _v(fields, "transactions") or []
        amts = [abs(float(t.get("debit") or t.get("credit") or 0)) for t in txs if isinstance(t, dict)]
        mean_amt = sum(amts) / len(amts) if amts else 0.0
        return {
            "log_opening": _slog(op),
            "log_closing": _slog(cl),
            "n_tx": float(len(txs)),
            "log_credits": _slog(cr),
            "log_debits": _slog(db),
            "balance_residual": min(1.0, abs(op + cr - db - cl) / max(abs(op), abs(cl), 1.0)),
            "max_tx_ratio": (max(amts) / mean_amt) if amts and mean_amt > 0 else 1.0,
            "negative_balance": 1.0 if cl < 0 else 0.0,
            "ocr_confidence": float(ocr_confidence),
        }
    return None


def vectorize(doc_type: str, row: dict[str, Any]) -> list[float]:
    return [float(row.get(k, DEFAULTS.get(k, 0.0)) or 0.0) for k in FEATURES[doc_type]]
