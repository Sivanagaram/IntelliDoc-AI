"""Risk assessment: rule engine + anomaly detector + clause text model -> weighted fusion with severity floor."""

from __future__ import annotations

import datetime as dt
import json
import logging
from collections.abc import Sequence
from functools import lru_cache
from pathlib import Path
from typing import Any

from intellidoc_ml.contracts import RISK_LEVELS, Finding, RiskContext, RiskResult
from intellidoc_ml.nlp.patterns import SENSITIVE_LABELS
from intellidoc_ml.risk.rules.engine import EvalContext, evaluate, render_message, validate_rule
from intellidoc_ml.utils.spans import locate_global

log = logging.getLogger(__name__)

RULES_VERSION = "rules-1.0.0"
SEVERITY_SCORE = {"low": 15.0, "medium": 40.0, "high": 70.0, "critical": 90.0}
SEVERITY_FLOOR = {"low": 0.0, "medium": 30.0, "high": 60.0, "critical": 85.0}
BASE_WEIGHTS = {"rules": 0.5, "anomaly": 0.25, "text_model": 0.25}
ANOMALY_FINDING_THRESHOLD = 60.0


@lru_cache(maxsize=1)
def default_rules() -> list[dict[str, Any]]:
    path = Path(__file__).parent / "rules" / "default_rules.json"
    rules: list[dict[str, Any]] = json.loads(path.read_text(encoding="utf-8"))
    for r in rules:
        errs = validate_rule(r["definition"])
        if errs:  # pragma: no cover - guarded by tests
            raise ValueError(f"default rule {r['code']} invalid: {errs}")
    return rules


def level_for(score: float) -> str:
    if score < 30:
        return "low"
    if score < 60:
        return "medium"
    if score < 85:
        return "high"
    return "critical"


def _today(ctx: RiskContext) -> str:
    t = ctx.org_settings.get("today")
    return str(t) if t else dt.date.today().isoformat()


def _variables(ctx: RiskContext) -> dict[str, Any]:
    confs = [p.confidence for p in ctx.text.pages if p.text.strip()] or [0.0]
    v: dict[str, Any] = {
        "today": _today(ctx),
        "doc_type": ctx.doc_type,
        "ocr.min_page_confidence": round(min(confs), 4),
        "ocr.mean_confidence": round(sum(confs) / len(confs), 4),
        "org": dict(ctx.org_settings),
    }
    counts: dict[str, int] = {}
    for e in ctx.entities:
        counts[e.label] = counts.get(e.label, 0) + 1
    for label, n in counts.items():
        v[f"entities.{label}.count"] = n
    for label in SENSITIVE_LABELS | {"PERSON", "EMAIL", "IBAN", "PHONE"}:
        v.setdefault(f"entities.{label}.count", 0)
    v["entities.SENSITIVE.count"] = sum(counts.get(lbl, 0) for lbl in SENSITIVE_LABELS)
    return v


def _fmt(v: Any) -> str:
    if isinstance(v, float):
        return f"{v:,.2f}"
    return str(v)


def _rule_findings(ctx: RiskContext, rules: Sequence[dict[str, Any]], variables: dict[str, Any]) -> list[Finding]:
    fields = {k: f.value for k, f in ctx.fields.items()}
    full = ctx.text.full_text()
    findings: list[Finding] = []
    for rule in rules:
        if rule.get("enabled", True) is False:
            continue
        applies = rule.get("applies_to") or ["*"]
        if "*" not in applies and ctx.doc_type not in applies:
            continue
        definition = rule.get("definition") or {}
        errs = validate_rule(definition)
        if errs:
            log.warning("skipping invalid rule %s: %s", rule.get("code"), errs)
            continue
        ectx = EvalContext(fields=fields, variables=variables, history=ctx.history, text=full)
        try:
            fired = evaluate(definition, ectx)
        except Exception as exc:  # a broken custom rule must never fail the document
            log.warning("rule %s raised %s", rule.get("code"), exc)
            continue
        if not fired:
            continue
        severity = str(rule.get("severity", "medium"))
        if severity not in RISK_LEVELS:
            severity = "medium"
        weight = float(rule.get("weight", 1.0))
        evidence: list[dict[str, Any]] = []
        for key in definition.get("evidence", []):
            f = ctx.fields.get(key)
            if f is not None and f.value is not None:
                evidence.append(
                    {"text": f"{key}: {_fmt(f.value)}", "page_number": f.page_number, "bbox": f.bbox, "field_key": key}
                )
        seen: set[tuple[int, int]] = set()
        for s, e in ectx.matches[:5]:
            if (s, e) in seen:
                continue
            seen.add((s, e))
            pno, _, _, bbox = locate_global(ctx.text, s, e)
            lo = max(0, full.rfind(".", 0, s) + 1)
            hi = full.find(".", e)
            snippet = " ".join(full[lo : (hi + 1 if hi != -1 else len(full))][:400].split())
            evidence.append({"text": snippet, "page_number": pno, "bbox": bbox})
        for rid in dict.fromkeys(ectx.related):
            evidence.append({"text": "Related document", "page_number": None, "bbox": None, "related_document_id": rid})
        message = render_message(str(definition.get("message", rule.get("name", rule.get("code", "")))), ectx)
        findings.append(
            Finding(
                code=str(rule.get("code")),
                title=str(rule.get("name") or rule.get("code")),
                category=str(rule.get("category", "compliance")),
                severity=severity,
                source="rule",
                score=round(min(100.0, SEVERITY_SCORE[severity] * weight), 2),
                evidence=tuple(evidence),
                explanation=message,
            )
        )
    return findings


def _anomaly(ctx: RiskContext, variables: dict[str, Any]) -> tuple[float | None, list[Finding], str | None]:
    from intellidoc_ml.risk import anomaly
    from intellidoc_ml.risk.features import ANOMALY_DOC_TYPES, extract_features

    if ctx.doc_type not in ANOMALY_DOC_TYPES:
        return None, [], None
    vendor = ctx.fields.get("vendor_name")
    stats = None
    if vendor is not None and vendor.value:
        try:
            stats = ctx.history.vendor_amount_stats(str(vendor.value))
        except Exception:
            stats = None
    feats = extract_features(ctx.doc_type, dict(ctx.fields), variables["ocr.mean_confidence"], stats)
    if feats is None:
        return None, [], None
    try:
        rows = ctx.history.numeric_history(ctx.doc_type)
    except Exception:
        rows = []
    res = anomaly.score(ctx.doc_type, feats, rows or None)
    if res is None:
        return None, [], None
    score, top, version = res
    findings: list[Finding] = []
    total_key = {"invoice": "invoice_total", "purchase_order": "total"}.get(ctx.doc_type, "closing_balance")
    tf = ctx.fields.get(total_key)
    ev_base = (
        (
            {
                "text": f"{total_key}: {_fmt(tf.value)}",
                "page_number": tf.page_number,
                "bbox": tf.bbox,
                "field_key": total_key,
            },
        )
        if tf is not None and tf.value is not None
        else ()
    )
    if score >= ANOMALY_FINDING_THRESHOLD:
        desc = ", ".join(f"{n}={v:g} (z={z:+.1f})" for n, v, z in top)
        findings.append(
            Finding(
                code=f"ANOMALY_{ctx.doc_type.upper()}",
                title=f"Unusual {ctx.doc_type.replace('_', ' ')} profile",
                category="fraud",
                severity="high" if score >= 85 else "medium",
                source="anomaly_model",
                score=round(score, 2),
                evidence=ev_base,
                explanation=f"The anomaly model ({version}) scored this document {score:.0f}/100. "
                f"Most unusual features: {desc}.",
            )
        )
    z = feats.get("vendor_z", 0.0)
    if stats and abs(z) >= 3:
        findings.append(
            Finding(
                code="VENDOR_AMOUNT_OUTLIER",
                title="Amount unusual for this vendor",
                category="fraud",
                severity="high" if abs(z) >= 5 else "medium",
                source="anomaly_model",
                score=round(min(100.0, 20 * abs(z)), 2),
                evidence=ev_base,
                explanation=f"The amount is {z:+.1f} standard deviations from this vendor's history "
                f"(mean {stats.get('mean', 0):,.2f}, n={int(stats.get('n', 0))}).",
            )
        )
    return score, findings, version


def _text_model(ctx: RiskContext) -> tuple[float | None, list[Finding], str | None]:
    if ctx.doc_type != "contract":
        return None, [], None
    from intellidoc_ml.risk.text_risk_model import SEVERITY, TITLES, get_text_model

    model = get_text_model()
    best: dict[str, Any] = {}
    for h in model.analyse(ctx.text):
        if h.label not in best or h.probability > best[h.label].probability:
            best[h.label] = h
    findings: list[Finding] = []
    text_score = 0.0
    for label in sorted(best):
        h = best[label]
        sev, w = SEVERITY[label]
        contribution = round(100.0 * h.probability * w, 2)
        text_score = max(text_score, contribution)
        pno, _, _, bbox = locate_global(ctx.text, h.start, h.end)
        findings.append(
            Finding(
                code=f"CLAUSE_{label.upper()}",
                title=TITLES[label],
                category="contractual",
                severity=sev,
                source="text_model",
                score=contribution,
                evidence=({"text": h.clause[:400], "page_number": pno, "bbox": bbox},),
                explanation=f"The clause-risk model flagged this clause as '{label.replace('_', ' ')}' "
                f"(probability {h.probability:.2f}).",
            )
        )
    return round(text_score, 2), findings, f"{model.version}"


def assess(ctx: RiskContext, rules: Sequence[dict[str, Any]]) -> RiskResult:
    variables = _variables(ctx)
    rule_findings = _rule_findings(ctx, rules, variables)
    prod = 1.0
    for f in rule_findings:
        prod *= 1.0 - min(100.0, f.score) / 100.0
    rule_score = round(100.0 * (1.0 - prod), 2)
    anomaly_score, anomaly_findings, anomaly_version = _anomaly(ctx, variables)
    text_score, text_findings, text_version = _text_model(ctx)

    components: dict[str, float] = {"rules": rule_score}
    if anomaly_score is not None:
        components["anomaly"] = anomaly_score
    if text_score is not None:
        components["text_model"] = text_score
    weights = dict(BASE_WEIGHTS)
    weights.update({k: float(v) for k, v in (ctx.org_settings.get("risk_weights") or {}).items() if k in weights})
    active = {k: weights[k] for k in components}
    total_w = sum(active.values()) or 1.0
    fused = sum(components[k] * active[k] / total_w for k in components)
    findings = tuple(
        sorted(
            rule_findings + anomaly_findings + text_findings,
            key=lambda f: (-RISK_LEVELS.index(f.severity), -f.score, f.code),
        )
    )
    floor = max(
        (SEVERITY_FLOOR[f.severity] for f in findings if f.source != "text_model" or f.score >= 50), default=0.0
    )
    score = round(min(100.0, max(fused, floor)), 2)
    out_components = {"rules": rule_score, "anomaly": anomaly_score or 0.0, "text_model": text_score or 0.0}
    versions = {"rules": RULES_VERSION}
    if anomaly_version:
        versions["anomaly"] = anomaly_version
    if text_version:
        versions["text_model"] = text_version
    return RiskResult(
        score=score, level=level_for(score), component_scores=out_components, findings=findings, model_versions=versions
    )
