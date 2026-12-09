# 04 — API Contracts

Base URL: `/api/v1`. JSON only, `snake_case` fields, UUIDs as strings, timestamps in ISO-8601 UTC.
This document is the source for `docs/architecture/openapi.yaml` (written by A0 in Phase 0). The frontend generates its TS types from that file **before** the backend exists. When the backend is implemented, its generated OpenAPI must match it. A11's contract test (schemathesis + an openapi-diff check) enforces this.

## Conventions

**Auth**: `Authorization: Bearer <access_token>`. Every endpoint except `/auth/*` and `/health` requires it. The role required is shown as `🔒role` (the hierarchy is admin > analyst > reviewer > viewer; a higher role satisfies a lower one).

**Pagination** (cursor-based):
```
GET /documents?limit=25&cursor=<opaque>
→ { "items": [...], "next_cursor": "..." | null, "total": 1234 }
```

**Error envelope** (all 4xx/5xx):
```json
{ "error": { "code": "DOCUMENT_NOT_FOUND", "message": "Document not found", "details": {}, "request_id": "..." } }
```
Standard codes: `VALIDATION_ERROR` 422, `UNAUTHENTICATED` 401, `FORBIDDEN` 403, `NOT_FOUND` 404, `CONFLICT` 409, `PAYLOAD_TOO_LARGE` 413, `UNSUPPORTED_MEDIA_TYPE` 415, `RATE_LIMITED` 429, `LLM_UNAVAILABLE` 503, `INTERNAL` 500. Each module defines its own codes, prefixed with its domain (e.g. `RISK_RULE_INVALID`).

**Idempotency**: `POST /documents` and `POST /documents/{id}/reprocess` accept an `Idempotency-Key` header.

---

## 1. Auth & users — A1

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/auth/register` | public | `{org_name, full_name, email, password}` | 201 `TokenPair` (creates org + admin user) |
| POST | `/auth/login` | public | `{email, password}` | 200 `TokenPair` |
| POST | `/auth/refresh` | public | `{refresh_token}` | 200 `TokenPair` (rotates) |
| POST | `/auth/logout` | any | `{refresh_token}` | 204 |
| GET | `/auth/me` | any | – | `UserMe` |
| GET | `/users` | 🔒admin | `?role&limit&cursor` | `Page[User]` |
| PATCH | `/users/{id}` | 🔒admin | `{role?, is_active?, full_name?}` | `User` |
| POST | `/users/invitations` | 🔒admin | `{email, role}` | 201 `Invitation` |
| POST | `/auth/invitations/accept` | public | `{token, full_name, password}` | `TokenPair` |
| GET | `/organization` | any | – | `Organization` |
| PATCH | `/organization` | 🔒admin | `{name?, settings?: OrgSettings}` | `Organization` |
| GET | `/audit-logs` | 🔒admin | `?action&actor_id&target_id&from&to&limit&cursor` | `Page[AuditLog]` |

```ts
TokenPair    { access_token, refresh_token, token_type: "bearer", expires_in: number }
UserMe       { id, email, full_name, role: Role, org: { id, name, slug } }
OrgSettings  { llm_provider: "gemini"|"openai", redact_pii: boolean, review_threshold: number, retention_days: number }
AuditLog     { id, actor: {id, full_name}|null, action, target_type, target_id, metadata, ip_address, created_at }
```

## 2. Documents — A2

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/documents` | 🔒analyst | `multipart/form-data`: `files[]` (1–20), `tags?` (csv) | 202 `{ items: UploadResult[] }` |
| GET | `/documents` | 🔒viewer | `?status&doc_type&risk_level&tag&q&from&to&sort=created_at:desc&limit&cursor` | `Page[DocumentSummary]` |
| GET | `/documents/{id}` | 🔒viewer | – | `DocumentDetail` |
| PATCH | `/documents/{id}` | 🔒analyst | `{tags?, filename?}` | `DocumentDetail` |
| DELETE | `/documents/{id}` | 🔒analyst | – | 204 (soft delete) |
| GET | `/documents/{id}/file` | 🔒viewer | – | original bytes (streamed, `Content-Disposition`) |
| GET | `/documents/{id}/pages` | 🔒viewer | – | `PageInfo[]` |
| GET | `/documents/{id}/pages/{n}/image` | 🔒viewer | `?width=` | `image/png` |
| POST | `/documents/{id}/reprocess` | 🔒analyst | `{stages?: StageKey[]}` (default all) | 202 `Job` |

```ts
UploadResult     { document_id, filename, status: "queued"|"duplicate"|"rejected", job_id?, duplicate_of?, error? }
DocumentSummary  { id, filename, mime_type, page_count, status, doc_type, classification_confidence,
                   risk_score, risk_level, open_findings: number, tags, uploaded_by:{id,full_name}, created_at, processed_at }
DocumentDetail   = DocumentSummary & { size_bytes, sha256, language, error_message,
                   latest_job: Job|null, summary: Summary|null }
PageInfo         { page_number, width_px, height_px, has_text_layer, ocr_confidence }
```

## 3. Jobs — A2

| Method | Path | Auth | Response |
|---|---|---|---|
| GET | `/jobs/{id}` | 🔒viewer | `Job` |
| GET | `/jobs/{id}/events` | 🔒viewer | `text/event-stream` (token via `?access_token=` because EventSource cannot set headers) |
| POST | `/jobs/{id}/cancel` | 🔒analyst | `Job` |
| GET | `/jobs` | 🔒admin | `?status&limit&cursor` → `Page[Job]` (queue monitor) |

```ts
Job        { id, document_id, status: JobStatus, stages: StageRun[], attempts, error, created_at, finished_at }
StageRun   { stage: StageKey, status: JobStatus, progress_pct, message, started_at, finished_at, metrics }
// SSE events:
event: stage   data: StageRun
event: status  data: { job_id, status, document_status }
event: done    data: { job_id, document_status }
```

## 4. OCR — A3

| Method | Path | Auth | Response |
|---|---|---|---|
| GET | `/documents/{id}/pages/{n}/ocr` | 🔒viewer | `PageOCR` |
| GET | `/documents/{id}/text` | 🔒viewer | `{ pages: [{page_number, text}] }` |

```ts
PageOCR   { page_number, engine, confidence, blocks: OCRBlock[] }
OCRBlock  { type: "text"|"title"|"table"|"list"|"figure", bbox: BBox, lines: { text, bbox: BBox, confidence }[] }
BBox      = [x0, y0, x1, y1]   // normalised 0..1, origin top-left
```

## 5. Extraction & review — A4

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/documents/{id}/classification` | 🔒viewer | – | `Classification` |
| GET | `/documents/{id}/entities` | 🔒viewer | `?label&page&pii_only` | `Entity[]` |
| GET | `/documents/{id}/fields` | 🔒viewer | – | `{ doc_type, schema: FieldSchema[], fields: Field[] }` |
| GET | `/field-schemas` | 🔒viewer | – | `Record<DocType, FieldSchema[]>` |
| GET | `/review/queue` | 🔒reviewer | `?reason&limit&cursor` | `Page[ReviewItem]` |
| PUT | `/documents/{id}/classification` | 🔒reviewer | `{doc_type}` | `Classification` (manual; triggers re-run of extract→summarize) |
| PATCH | `/documents/{id}/fields/{field_key}` | 🔒reviewer | `{value}` | `Field` |
| POST | `/documents/{id}/entities` | 🔒reviewer | `{label, text, page_number, bbox?}` | 201 `Entity` |
| DELETE | `/documents/{id}/entities/{entity_id}` | 🔒reviewer | – | 204 |
| POST | `/documents/{id}/review/complete` | 🔒reviewer | – | `DocumentDetail` (status → completed) |
| POST | `/review/exports` | 🔒admin | `{target_types[], since?}` | 201 `{export_id, counts, download_url}` (JSONL for training) |

```ts
Classification { doc_type, confidence, probabilities: Record<DocType, number>, model_version, is_manual }
Entity         { id, label, text, normalized, page_number, bbox, confidence, is_pii, source }
FieldSchema    { key, label, type: "string"|"number"|"date"|"money"|"line_items", required: boolean }
Field          { key, value: string|number|object|null, page_number, bbox, confidence, is_manual }
ReviewItem     { document: DocumentSummary, reasons: ("low_class_conf"|"low_field_conf"|"critical_risk")[] }
```

## 6. Risk — A5

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/documents/{id}/risk` | 🔒viewer | – | `RiskAssessment` |
| GET | `/risk/findings` | 🔒viewer | `?status&severity&category&doc_type&document_id&limit&cursor` | `Page[FindingWithDoc]` |
| PATCH | `/risk/findings/{id}` | 🔒reviewer | `{status: "confirmed"|"dismissed", note?}` | `Finding` |
| GET | `/risk/rules` | 🔒analyst | `?category&enabled` | `RiskRule[]` (global + org overrides) |
| POST | `/risk/rules` | 🔒admin | `RiskRuleCreate` | 201 `RiskRule` |
| PATCH | `/risk/rules/{id}` | 🔒admin | partial `RiskRuleCreate` | `RiskRule` |
| POST | `/risk/rules/validate` | 🔒admin | `{definition}` | `{valid, errors[]}` |
| POST | `/risk/rules/{id}/test` | 🔒admin | `{document_id}` | `{matched, evidence[]}` (dry-run) |

```ts
RiskAssessment { id, score, level, component_scores: { rules, anomaly, text_model }, findings: Finding[], model_versions, created_at }
Finding        { id, source, code, title, category, severity, score_contribution,
                 evidence: { text, page_number, bbox, field_key?, related_document_id? }[],
                 explanation, status, status_note, status_by, status_at }
RiskRule       { id, org_id|null, code, name, description, category, applies_to: DocType[], severity, weight, definition, is_enabled }
```

## 7. Search — A6

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| POST | `/search` | 🔒viewer | `SearchRequest` | `SearchResponse` |
| GET | `/documents/{id}/similar` | 🔒viewer | `?k=5` | `{ items: {document: DocumentSummary, score}[] }` |
| GET | `/models` | 🔒admin | `?task` | `MLModel[]` |
| POST | `/models/{id}/activate` | 🔒admin | – | `MLModel` (emits `models.activated`) |
| POST | `/search/reindex` | 🔒admin | `{document_ids?}` | 202 `{ job_ids[] }` |

```ts
SearchRequest  { query: string, mode: "hybrid"|"semantic"|"keyword" = "hybrid", k: number = 20,
                 filters?: { doc_types?, risk_levels?, date_from?, date_to?, tags?, document_ids? } }
SearchResponse { query, took_ms, results: SearchHit[] }
SearchHit      { chunk_id, document: { id, filename, doc_type, risk_level }, page_number, snippet, highlights: [start,end][],
                 bbox, score, scores: { dense, keyword } }
MLModel        { id, name, task, version, framework, metrics, is_active, activated_at, created_at }
```

## 8. GenAI — A7

| Method | Path | Auth | Request | Response |
|---|---|---|---|---|
| GET | `/documents/{id}/summary` | 🔒viewer | `?kind=executive` | `Summary` |
| POST | `/documents/{id}/summary` | 🔒analyst | `{kind}` | `Summary` (regenerate) |
| POST | `/risk/findings/{id}/explain` | 🔒viewer | – | `{ explanation }` (cached into finding.explanation) |
| GET | `/chat/sessions` | 🔒viewer | `?limit&cursor` | `Page[ChatSession]` |
| POST | `/chat/sessions` | 🔒viewer | `{title?, document_ids?}` | 201 `ChatSession` |
| GET | `/chat/sessions/{id}` | 🔒viewer | – | `ChatSession & { messages: ChatMessage[] }` |
| DELETE | `/chat/sessions/{id}` | 🔒viewer | – | 204 |
| POST | `/chat/sessions/{id}/messages` | 🔒viewer | `{content, stream?: boolean}` | `ChatMessage`, or `text/event-stream` if `stream=true` |
| POST | `/chat/messages/{id}/feedback` | 🔒viewer | `{value: -1\|1}` | 204 |

```ts
Summary      { kind, content, key_points: string[], provider, model, created_at }
ChatSession  { id, title, document_ids, created_at, updated_at }
ChatMessage  { id, role, content, citations: Citation[], created_at }
Citation     { index: number, chunk_id, document_id, filename, page_number, snippet, bbox, score }
// stream events:
event: citations data: Citation[]                // sent first
event: token     data: { delta: string }
event: done      data: ChatMessage
event: error     data: { code, message }
```

## 9. Dashboard — A10

| Method | Path | Auth | Response |
|---|---|---|---|
| GET | `/dashboard/overview` | 🔒viewer | `?from&to` → `Overview` |
| GET | `/dashboard/risk-trend` | 🔒viewer | `?from&to&bucket=day` → `{ buckets: {t, low, medium, high, critical}[] }` |
| GET | `/dashboard/top-findings` | 🔒viewer | `?limit=10` → `{ items: {code, title, count, severity}[] }` |
| GET | `/dashboard/pipeline-health` | 🔒admin | `{ queue_depth, failed_24h, stage_latency: {stage, p50_ms, p95_ms}[] }` |

```ts
Overview { documents_total, processed_today, needs_review, failed, avg_risk_score,
           by_type: Record<DocType, number>, by_risk: Record<RiskLevel, number> }
```

## 10. System — A0

`GET /health` → `{status, version}` · `GET /health/ready` → checks DB, storage, FAISS dir, and model cache · `GET /metrics` (Prometheus, internal network only).

---

## Internal service contracts

These are Python interfaces other modules may call (rule M-2). They are declared as `Protocol`s in `app/contracts/services.py` (A0). Each owner implements them in its own `service.py`, and they are bound in `core/module_registry.py`.

```python
class DocumentReader(Protocol):                      # implemented by A2
    async def get(self, s, org_id, document_id) -> DocumentRef: ...
    async def get_pages(self, s, org_id, document_id) -> list[PageRef]: ...   # includes text + ocr_json
    async def set_denormalised(self, s, document_id, *, doc_type=None, risk_score=None, risk_level=None,
                               status=None, full_text_tsv_from_pages=False) -> None: ...

class JobScheduler(Protocol):                        # implemented by A2
    async def enqueue(self, s, org_id, document_id, stages: list[StageKey], requested_by=None, priority=5) -> UUID: ...

class ExtractionReader(Protocol):                    # implemented by A4
    async def get_classification(self, s, document_id) -> ClassificationDTO | None: ...
    async def get_fields(self, s, document_id) -> dict[str, FieldDTO]: ...
    async def get_entities(self, s, document_id, labels: set[str] | None = None) -> list[EntityDTO]: ...
    async def find_entity_occurrences(self, s, org_id, label, normalized, exclude_document_id) -> list[EntityOccurrence]: ...
    async def find_field_occurrences(self, s, org_id, field_key, value, exclude_document_id) -> list[UUID]: ...

class RiskReader(Protocol):                          # implemented by A5
    async def get_current(self, s, document_id) -> RiskAssessmentDTO | None: ...

class Retriever(Protocol):                           # implemented by A6
    async def retrieve(self, s, org_id, query: str, k: int, document_ids: list[UUID] | None = None) -> list[RetrievedChunk]: ...
    async def near_duplicates(self, s, org_id, document_id, doc_type: str, threshold: float = 0.97) -> list[tuple[UUID, float]]: ...

class AuditWriter(Protocol):                         # implemented by A1
    async def log(self, s, org_id, action: str, *, actor_id=None, target_type=None, target_id=None, metadata=None) -> None: ...
```

All DTOs live in `app/contracts/*.py` (A0). **No module returns ORM objects across a boundary.**
