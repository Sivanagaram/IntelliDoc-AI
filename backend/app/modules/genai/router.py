from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import AsyncIterator
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

import structlog
from fastapi import APIRouter, Depends, Query, Response
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.contracts.dto import SummaryOut
from app.core.db import get_session, get_sessionmaker
from app.core.errors import LLMUnavailable, NotFound
from app.core.ml import MLNotAvailable, get_ml, run_ml
from app.core.pagination import Page, paginate
from app.core.schemas import Schema
from app.core.security import CurrentUser, require_role, utcnow
from app.core.sse import sse_event, sse_response
from app.modules.documents import service as docs
from app.modules.genai import service
from app.modules.genai.models import ChatMessage, ChatSession
from app.modules.risk import service as risk_service
from app.modules.users import service as users_service

router = APIRouter(tags=["genai"])
log = structlog.get_logger("genai")

Kind = Literal["executive", "key_points", "risk_explanation"]


class SummaryIn(Schema):
    kind: Kind = "executive"


class ExplainOut(Schema):
    explanation: str


class Citation(Schema):
    index: int
    chunk_id: UUID
    document_id: UUID
    filename: str
    page_number: int
    snippet: str
    bbox: list[float] | None
    score: float


class ChatMessageOut(Schema):
    id: UUID
    role: Literal["user", "assistant", "system"]
    content: str
    citations: list[Citation]
    created_at: datetime


class ChatSessionOut(Schema):
    id: UUID
    title: str | None
    document_ids: list[UUID]
    created_at: datetime
    updated_at: datetime


class ChatSessionDetail(ChatSessionOut):
    messages: list[ChatMessageOut]


class ChatSessionCreate(Schema):
    title: str | None = Field(None, max_length=200)
    document_ids: list[UUID] | None = None


class MessageIn(Schema):
    content: str = Field(min_length=1, max_length=8000)
    stream: bool = False


class FeedbackIn(Schema):
    value: Literal[-1, 1]


def _ml() -> Any:
    try:
        return get_ml()
    except MLNotAvailable as exc:
        raise LLMUnavailable(f"GenAI unavailable: {exc}") from exc


# --------------------------------------------------------------------------- summaries / explanations
@router.get("/documents/{document_id}/summary", response_model=SummaryOut)
async def get_summary(document_id: UUID, kind: Kind = "executive", user: CurrentUser = Depends(require_role("viewer")),
                      s: AsyncSession = Depends(get_session)) -> SummaryOut:
    await docs.get_document(s, user.org_id, document_id)
    out = await service.get_summary_out(s, user.org_id, document_id, kind)
    if out is None:
        raise NotFound("Summary not available yet", code="SUMMARY_NOT_FOUND")
    return out


@router.post("/documents/{document_id}/summary", response_model=SummaryOut)
async def regenerate_summary(document_id: UUID, body: SummaryIn | None = None,
                             user: CurrentUser = Depends(require_role("analyst")),
                             s: AsyncSession = Depends(get_session)) -> SummaryOut:
    await docs.get_document(s, user.org_id, document_id)
    settings = await users_service.get_org_settings(s, user.org_id)
    try:
        row = await service.generate_summary(s, _ml(), user.org_id, document_id, (body or SummaryIn()).kind, settings,
                                             actor_id=user.id)
    except LLMUnavailable:
        raise
    except Exception as exc:  # noqa: BLE001
        log.exception("summary_failed")
        raise LLMUnavailable(f"Summary generation failed: {exc}") from exc
    await s.commit()
    return service.summary_out(row)


@router.post("/risk/findings/{finding_id}/explain", response_model=ExplainOut)
async def explain_finding(finding_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                          s: AsyncSession = Depends(get_session)) -> ExplainOut:
    fd = await risk_service.get_finding(s, user.org_id, finding_id)
    doc = await docs.get_document(s, user.org_id, fd.document_id)
    settings = await users_service.get_org_settings(s, user.org_id)
    payload = {k: v for k, v in risk_service.finding_out(fd).items() if k not in ("status_by", "status_at", "id")}
    payload.update({"document": {"filename": doc.filename, "doc_type": doc.doc_type}})
    ml = _ml()
    redact = service.redact_flag(settings)
    try:
        explanation = await run_ml(ml.explain_finding, payload, settings.get("llm_provider"), redact=redact)
    except Exception as exc:  # noqa: BLE001
        raise LLMUnavailable(f"Explanation failed: {exc}") from exc
    fd.explanation = explanation
    prov = service.resolve_provider(ml, settings.get("llm_provider"))
    await service.log_llm_call(s, user.org_id, purpose="risk.explain", provider=prov,
                               model="explain_finding", prompt_text=str(payload), actor_id=user.id,
                               target_type="risk_finding", target_id=fd.id, response_text=explanation,
                               redacted=service.was_redacted(redact, prov), extra={"redact_requested": redact})
    await s.commit()
    return ExplainOut(explanation=explanation)


# --------------------------------------------------------------------------- chat sessions
@router.get("/chat/sessions", response_model=Page[ChatSessionOut])
async def list_sessions(limit: int = 25, cursor: str | None = None, user: CurrentUser = Depends(require_role("viewer")),
                        s: AsyncSession = Depends(get_session)) -> Page[ChatSessionOut]:
    stmt = (service.SessionRepo(s, user.org_id).select().where(ChatSession.user_id == user.id)
            .order_by(ChatSession.updated_at.desc(), ChatSession.id))
    rows, nxt, total = await paginate(s, stmt, limit=limit, cursor=cursor, sort="chat")
    return Page[ChatSessionOut](items=[ChatSessionOut(**service.session_out(r[0])) for r in rows], next_cursor=nxt,
                                total=total)


@router.post("/chat/sessions", response_model=ChatSessionOut, status_code=201)
async def create_session(body: ChatSessionCreate, user: CurrentUser = Depends(require_role("viewer")),
                         s: AsyncSession = Depends(get_session)) -> ChatSessionOut:
    ids = list(dict.fromkeys(body.document_ids or []))
    if ids:
        found = await docs.summaries_by_ids(s, user.org_id, ids)
        missing = [str(i) for i in ids if i not in found]
        if missing:
            raise NotFound("Some documents were not found", code="DOCUMENT_NOT_FOUND", details={"missing": missing})
    cs = ChatSession(org_id=user.org_id, user_id=user.id, title=body.title, document_ids=ids)
    service.SessionRepo(s, user.org_id).add(cs)
    await s.commit()
    await s.refresh(cs)
    return ChatSessionOut(**service.session_out(cs))


@router.get("/chat/sessions/{session_id}", response_model=ChatSessionDetail)
async def get_chat_session(session_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                           s: AsyncSession = Depends(get_session)) -> ChatSessionDetail:
    cs = await service.get_session_for(s, user.org_id, user.id, session_id)
    msgs = (await s.execute(select(ChatMessage).where(ChatMessage.session_id == cs.id)
                            .order_by(ChatMessage.created_at, ChatMessage.id))).scalars()
    return ChatSessionDetail(**service.session_out(cs),
                             messages=[ChatMessageOut(**service.message_out(m)) for m in msgs])


@router.delete("/chat/sessions/{session_id}", status_code=204)
async def delete_chat_session(session_id: UUID, user: CurrentUser = Depends(require_role("viewer")),
                              s: AsyncSession = Depends(get_session)) -> Response:
    cs = await service.get_session_for(s, user.org_id, user.id, session_id)
    await s.delete(cs)
    await s.commit()
    return Response(status_code=204)


async def _save_assistant(s: AsyncSession, cs: ChatSession, content: str, citations: list[dict[str, Any]],
                          provider: str, model: str, latency_ms: int, input_tokens: int | None = None,
                          output_tokens: int | None = None) -> ChatMessage:
    m = ChatMessage(session_id=cs.id, role="assistant", content=content, citations=citations, provider=provider,
                    model=model, latency_ms=latency_ms, input_tokens=input_tokens, output_tokens=output_tokens)
    s.add(m)
    cs.updated_at = utcnow()
    await s.flush()
    return m


def _jsonable_citations(cits: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{**c, "chunk_id": str(c["chunk_id"]), "document_id": str(c["document_id"])} for c in cits]


@router.post("/chat/sessions/{session_id}/messages", response_model=ChatMessageOut)
async def post_message(session_id: UUID, body: MessageIn, stream: bool | None = Query(None),
                       user: CurrentUser = Depends(require_role("viewer")),
                       s: AsyncSession = Depends(get_session)) -> Any:
    if stream is not None:
        body.stream = stream
    cs = await service.get_session_for(s, user.org_id, user.id, session_id)
    ml = _ml()
    settings = await users_service.get_org_settings(s, user.org_id)
    history = await service.history_pairs(s, cs.id)
    s.add(ChatMessage(session_id=cs.id, role="user", content=body.content))
    if not cs.title:
        cs.title = body.content.strip().splitlines()[0][:80]
    cs.updated_at = utcnow()
    await s.commit()
    # RAW chunks + the org's redact flag go to ML; ML redacts for external providers (contract v1.1)
    chunks = await service.retrieve_for_chat(s, user.org_id, cs, body.content)
    redact = service.redact_flag(settings)
    snippets = {c.chunk_id: c.text for c in chunks}
    provider = settings.get("llm_provider")
    prompt_text = body.content + "\n" + "\n".join(c.text for c in chunks)

    if not body.stream:
        t0 = time.perf_counter()
        try:
            result = await run_ml(ml.answer, body.content, chunks, history, provider, redact=redact)
        except Exception as exc:  # noqa: BLE001
            raise LLMUnavailable(f"Answer generation failed: {exc}") from exc
        cits = service.citation_dicts(list(result.citations), snippets)
        m = await _save_assistant(s, cs, result.content, _jsonable_citations(cits), result.provider, result.model,
                                  int((time.perf_counter() - t0) * 1000), result.input_tokens, result.output_tokens)
        await service.log_llm_call(s, user.org_id, purpose="chat.answer", provider=result.provider, model=result.model,
                                   prompt_text=prompt_text, actor_id=user.id, target_type="chat_session",
                                   target_id=cs.id, input_tokens=result.input_tokens,
                                   output_tokens=result.output_tokens,
                                   redacted=service.was_redacted(redact, result.provider),
                                   response_text=result.content,
                                   extra={"chunks": len(chunks), "redact_requested": redact})
        await s.commit()
        await s.refresh(m)
        return ChatMessageOut(**service.message_out(m))

    all_cits = service.citation_dicts(chunks, snippets)
    org_id, user_id, sid = user.org_id, user.id, cs.id

    async def gen() -> AsyncIterator[str]:
        yield sse_event("citations", all_cits)
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[tuple[str, Any]] = asyncio.Queue()
        stop = threading.Event()

        def produce() -> None:
            try:
                for tok in ml.answer_stream(body.content, chunks, history, provider, redact=redact):
                    if stop.is_set():
                        break
                    loop.call_soon_threadsafe(q.put_nowait, ("token", tok))
                loop.call_soon_threadsafe(q.put_nowait, ("end", None))
            except Exception as exc:  # noqa: BLE001
                loop.call_soon_threadsafe(q.put_nowait, ("error", exc))

        t0 = time.perf_counter()
        th = threading.Thread(target=produce, name="chat-stream", daemon=True)
        th.start()
        parts: list[str] = []
        try:
            while True:
                kind, val = await q.get()
                if kind == "token":
                    parts.append(str(val))
                    yield sse_event("token", {"delta": str(val)})
                elif kind == "error":
                    yield sse_event("error", {"code": "LLM_UNAVAILABLE", "message": str(val)})
                    return
                else:
                    break
            content = "".join(parts)
            cited = service.referenced(all_cits, content) or all_cits
            async with get_sessionmaker()() as s2:
                cs2 = await service.get_session_for(s2, org_id, user_id, sid)
                prov = await run_ml(service.resolve_provider, ml, provider)
                m = await _save_assistant(s2, cs2, content, _jsonable_citations(cited), prov, "stream",
                                          int((time.perf_counter() - t0) * 1000))
                await service.log_llm_call(s2, org_id, purpose="chat.answer_stream", provider=prov, model="stream",
                                           prompt_text=prompt_text, actor_id=user_id, target_type="chat_session",
                                           target_id=sid, redacted=service.was_redacted(redact, prov),
                                           response_text=content,
                                           extra={"chunks": len(chunks), "redact_requested": redact})
                await s2.commit()
                await s2.refresh(m)
                yield sse_event("done", ChatMessageOut(**service.message_out(m)))
        finally:
            stop.set()

    return sse_response(gen())


@router.post("/chat/messages/{message_id}/feedback", status_code=204)
async def message_feedback(message_id: UUID, body: FeedbackIn, user: CurrentUser = Depends(require_role("viewer")),
                           s: AsyncSession = Depends(get_session)) -> Response:
    m = (await s.execute(select(ChatMessage).join(ChatSession, ChatSession.id == ChatMessage.session_id).where(
        ChatMessage.id == message_id, ChatSession.org_id == user.org_id, ChatSession.user_id == user.id)))\
        .scalar_one_or_none()
    if m is None:
        raise NotFound("Message not found", code="CHAT_MESSAGE_NOT_FOUND")
    m.feedback = body.value
    await s.commit()
    return Response(status_code=204)
