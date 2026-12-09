"""Summaries, finding explanations, RAG chat. Every LLM call is audit-logged (`llm.call`)."""
from __future__ import annotations

import hashlib
import re
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.dto import SummaryOut
from app.core.errors import NotFound
from app.core.repository import TenantScopedRepository
from app.core.schemas import bbox_out
from app.modules.audit import service as audit
from app.modules.genai.models import ChatMessage, ChatSession, DocumentSummary

CITE_RE = re.compile(r"\[(\d{1,3})\]")


class SummaryRepo(TenantScopedRepository[DocumentSummary]):
    model = DocumentSummary


class SessionRepo(TenantScopedRepository[ChatSession]):
    model = ChatSession


def resolve_provider(ml: Any, requested: str | None) -> str:
    """Name of the provider that will actually answer (e.g. 'extractive' when no API key is configured).

    Prefers an ML-side hook (`ml.resolve_provider`), then `intellidoc_ml.genai.providers.resolve_name`;
    falls back to 'extractive' when neither is available (e.g. a fake ML in tests)."""
    hook = getattr(ml, "resolve_provider", None)
    try:
        if callable(hook):
            return str(hook(requested))
        from intellidoc_ml.genai.providers import resolve_name

        return str(resolve_name(requested))
    except Exception:  # noqa: BLE001
        return "extractive"


def sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "ignore")).hexdigest()


async def log_llm_call(s: AsyncSession, org_id: UUID, *, purpose: str, provider: str, model: str, prompt_text: str,
                       actor_id: UUID | None = None, target_type: str | None = None, target_id: UUID | None = None,
                       input_tokens: int | None = None, output_tokens: int | None = None, redacted: bool = False,
                       response_text: str | None = None, extra: dict[str, Any] | None = None) -> None:
    meta: dict[str, Any] = {"purpose": purpose, "provider": provider, "model": model,
                            "prompt_sha256": sha256(prompt_text), "input_tokens": input_tokens,
                            "output_tokens": output_tokens, "redacted": redacted}
    if response_text is not None:
        meta["response_sha256"] = sha256(response_text)
    meta.update(extra or {})
    from app.core import metrics

    metrics.LLM_CALLS.labels(provider or "unknown", purpose).inc()
    await audit.log(s, org_id, "llm.call", actor_id=actor_id, target_type=target_type, target_id=target_id,
                    metadata=meta)


# --------------------------------------------------------------------------- redaction (owned by ML, v1.1)
LOCAL_PROVIDERS = frozenset({"extractive"})


def redact_flag(org_settings: dict[str, Any]) -> bool:
    """The org's redact_pii setting, passed as `redact=` to every ML generative call (ML owns redaction)."""
    return bool(org_settings.get("redact_pii", True))


def was_redacted(redact: bool, provider: str) -> bool:
    """Audit flag: PII is only redacted when the org asks for it AND the text left the process (external LLM)."""
    return bool(redact) and provider not in LOCAL_PROVIDERS


# --------------------------------------------------------------------------- summaries
def summary_out(sm: DocumentSummary) -> SummaryOut:
    kp = sm.key_points if isinstance(sm.key_points, list) else []
    return SummaryOut(kind=sm.kind, content=sm.content, key_points=[str(x) for x in kp], provider=sm.provider,
                      model=sm.model, created_at=sm.created_at)


async def get_summary_row(s: AsyncSession, org_id: UUID, document_id: UUID, kind: str) -> DocumentSummary | None:
    return (await s.execute(SummaryRepo(s, org_id).select().where(DocumentSummary.document_id == document_id,
                                                                   DocumentSummary.kind == kind))).scalar_one_or_none()


async def get_summary_out(s: AsyncSession, org_id: UUID, document_id: UUID, kind: str) -> SummaryOut | None:
    row = await get_summary_row(s, org_id, document_id, kind)
    return summary_out(row) if row else None


async def upsert_summary(s: AsyncSession, org_id: UUID, document_id: UUID, kind: str, result: Any) -> DocumentSummary:
    row = await get_summary_row(s, org_id, document_id, kind)
    if row is None:
        row = DocumentSummary(org_id=org_id, document_id=document_id, kind=kind)
        SummaryRepo(s, org_id).add(row)
    row.content = result.content
    row.key_points = list(result.key_points or [])
    row.provider = result.provider
    row.model = result.model
    row.prompt_version = result.prompt_version
    row.input_tokens = result.input_tokens
    row.output_tokens = result.output_tokens
    from app.core.security import utcnow

    row.created_at = utcnow()
    await s.flush()
    return row


async def risk_result_for(s: AsyncSession, org_id: UUID, document_id: UUID) -> Any:
    """Rebuild `intellidoc_ml.contracts.RiskResult` from the current assessment (or None)."""
    from intellidoc_ml.contracts import Finding, RiskResult

    from app.modules.risk import service as risk_service

    a = await risk_service.current_assessment(s, org_id, document_id)
    if a is None:
        return None
    findings = await risk_service.findings_for(s, org_id, a.id)
    return RiskResult(score=float(a.score), level=a.level, component_scores=dict(a.component_scores or {}),
                      model_versions=dict(a.model_versions or {}),
                      findings=tuple(Finding(code=fd.code, title=fd.title, category=fd.category or "",
                                             severity=fd.severity, source=fd.source,
                                             score=float(fd.score_contribution),
                                             evidence=tuple(fd.evidence or ()), explanation=fd.explanation or "")
                                     for fd in findings if fd.status != "dismissed"))


async def generate_summary(s: AsyncSession, ml: Any, org_id: UUID, document_id: UUID, kind: str,
                           org_settings: dict[str, Any], actor_id: UUID | None = None) -> DocumentSummary:
    from app.core.ml import run_ml
    from app.modules.documents import service as docs
    from app.modules.extraction import service as ex

    doc = await docs.get_document(s, org_id, document_id, include_deleted=True)
    text_doc = await docs.load_document_text(s, org_id, document_id)
    fields = await ex.ml_fields(s, org_id, document_id, doc.doc_type)
    risk = await risk_result_for(s, org_id, document_id)
    redact = redact_flag(org_settings)   # raw text goes to ML; ML redacts for external providers
    provider = org_settings.get("llm_provider")
    if kind == "risk_explanation":
        lines = []
        for fd in (risk.findings if risk else ())[:5]:
            expl = await run_ml(ml.explain_finding, {"code": fd.code, "title": fd.title, "category": fd.category,
                                                    "severity": fd.severity, "explanation": fd.explanation,
                                                    "evidence": list(fd.evidence)}, provider, redact=redact)
            lines.append(expl)
        from intellidoc_ml.contracts import SummaryResult

        content = "\n\n".join(lines) or "No open risk findings for this document."
        top = (risk.findings if risk else ())[:5]
        result = SummaryResult(content=content, key_points=tuple(fd.title for fd in top),
                               provider=resolve_provider(ml, provider), model="explain_finding",
                               prompt_version="risk_explain_v1")
    else:
        result = await run_ml(ml.summarize, text_doc, fields, risk, provider, redact=redact)
    row = await upsert_summary(s, org_id, document_id, kind, result)
    await log_llm_call(s, org_id, purpose=f"summary.{kind}", provider=result.provider, model=result.model,
                       prompt_text=text_doc.full_text(), actor_id=actor_id, target_type="document",
                       target_id=document_id, input_tokens=result.input_tokens, output_tokens=result.output_tokens,
                       redacted=was_redacted(redact, result.provider), response_text=result.content,
                       extra={"prompt_version": result.prompt_version, "redact_requested": redact})
    return row


# --------------------------------------------------------------------------- chat
def session_out(cs: ChatSession) -> dict[str, Any]:
    return {"id": cs.id, "title": cs.title, "document_ids": list(cs.document_ids or []), "created_at": cs.created_at,
            "updated_at": cs.updated_at}


def message_out(m: ChatMessage) -> dict[str, Any]:
    return {"id": m.id, "role": m.role, "content": m.content, "citations": m.citations or [],
            "created_at": m.created_at}


async def get_session_for(s: AsyncSession, org_id: UUID, user_id: UUID, session_id: UUID) -> ChatSession:
    cs = (await s.execute(SessionRepo(s, org_id).select().where(ChatSession.id == session_id,
                                                                 ChatSession.user_id == user_id))).scalar_one_or_none()
    if cs is None:
        raise NotFound("Chat session not found", code="CHAT_SESSION_NOT_FOUND")
    return cs


async def history_pairs(s: AsyncSession, session_id: UUID, turns: int = 6) -> list[tuple[str, str]]:
    rows = list((await s.execute(select(ChatMessage).where(ChatMessage.session_id == session_id)
                                 .order_by(ChatMessage.created_at.desc()).limit(turns * 2))).scalars())
    return [(m.role, m.content) for m in reversed(rows) if m.role in ("user", "assistant")]


def citation_dicts(chunks: list[Any], snippets: dict[str, str] | None = None) -> list[dict[str, Any]]:
    out = []
    for i, c in enumerate(chunks, start=1):
        snippet = (snippets or {}).get(c.chunk_id, c.text)
        out.append({"index": i, "chunk_id": c.chunk_id, "document_id": c.document_id, "filename": c.filename,
                    "page_number": c.page_number, "snippet": snippet[:400],
                    "bbox": bbox_out(c.bbox) if c.bbox else None, "score": round(float(c.score), 6)})
    return out


def referenced(citations: list[dict[str, Any]], content: str) -> list[dict[str, Any]]:
    used = {int(n) for n in CITE_RE.findall(content)}
    picked = [c for c in citations if c["index"] in used]
    return picked


async def retrieve_for_chat(s: AsyncSession, org_id: UUID, cs: ChatSession, question: str) -> list[Any]:
    """Retrieve RAW chunks for RAG (scoped to the session's documents). Redaction happens inside ML."""
    from app.modules.search import service as search_service

    return await search_service.retrieve(s, org_id, question, k=8,
                                         document_ids=list(cs.document_ids or []) or None)
