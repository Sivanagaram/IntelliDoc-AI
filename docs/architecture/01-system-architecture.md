# 01 — System Architecture

> Status: **Design baseline v1.0** (2026-12-08). Changes go through the Platform agent (A0). See [06-agent-tasks.md](06-agent-tasks.md).

## 1. Requirements analysis

### 1.1 Product goal
IntelliDoc AI takes in business documents (invoices, contracts, bank statements, ID documents, purchase orders, insurance claims, and generic letters). It turns them into structured, searchable data, finds risk (fraud, compliance gaps, anomalies, PII exposure, and unfavourable contract clauses), and lets users ask questions about the documents in natural language and get answers with citations.

### 1.2 Functional requirements

| ID | Capability | Description |
|----|-----------|-------------|
| FR-01 | Auth & tenancy | Email/password login, JWT access + refresh tokens, organisations (multi-tenant), roles: `admin`, `analyst`, `reviewer`, `viewer`. |
| FR-02 | Ingestion | Upload PDF (native/scanned), PNG/JPG/TIFF, DOCX. Max 50 MB, max 200 pages. Batch upload. SHA-256 dedup per org. |
| FR-03 | Pre-processing | PDF→image rasterisation, deskew, denoise, orientation fix, native-text detection (skip OCR when a text layer exists). |
| FR-04 | OCR | PaddleOCR text + bounding boxes + confidence per line; layout blocks (paragraph/table/header); per-page language detection. |
| FR-05 | Classification | Predict the document type with a confidence score. If confidence is below the threshold, route the document to human review. |
| FR-06 | Entity extraction | NER (persons, orgs, dates, money, addresses), domain entities (IBAN, SWIFT, PAN, GSTIN, VAT, invoice no., policy no.), and PII flags. |
| FR-07 | Field extraction | Typed key-value fields per document type (e.g. invoice: `vendor_name`, `invoice_total`, `due_date`, `line_items[]`), with confidence and source bbox. |
| FR-08 | Risk detection | Rule-based checks plus ML anomaly and risk models, combined into one document risk score (0–100), a level (`low`/`medium`/`high`/`critical`), and explainable findings. |
| FR-09 | Semantic search | Hybrid search across an org's documents: dense (FAISS) + keyword (Postgres FTS), with filters (type, date, risk level). |
| FR-10 | GenAI | Document summary, RAG Q&A chat with citations to page/chunk, risk explanation in plain language. Provider: Gemini or OpenAI (configurable). |
| FR-11 | Human-in-the-loop | Reviewers correct the class, fields, and entities, and accept or dismiss risk findings. Corrections are stored as training feedback. |
| FR-12 | Dashboard | KPIs: documents processed, risk distribution, top findings, processing latency, review queue. |
| FR-13 | Audit | Immutable audit log of user actions and of every data payload sent to an LLM. |
| FR-14 | Model management | Model registry (version, metrics, active flag), offline training scripts, re-index jobs. |
| FR-15 | Live progress | Pipeline progress streamed to the UI via Server-Sent Events (SSE). |

### 1.3 Non-functional requirements

| Area | Target |
|------|--------|
| Latency | 10-page scanned PDF processed end-to-end in < 60 s on CPU (P95), < 20 s with GPU. Search P95 < 500 ms. |
| Throughput | 1 000 docs/day per worker node. Workers scale horizontally. |
| Accuracy (initial) | Classification macro-F1 ≥ 0.90; field extraction F1 ≥ 0.85; OCR CER ≤ 5 % on clean scans. |
| Security | Tenant isolation on every query (`org_id`), encrypted secrets, PII redaction before LLM calls (configurable), OWASP ASVS L2. |
| Explainability | Every risk finding has `rule_id`/`model_id`, evidence text, and a source location. |
| Reliability | Idempotent pipeline stages with retries. A failed stage does not lose earlier results. |
| Portability | `docker compose up` runs the full stack locally. No cloud lock-in. |

### 1.4 Out of scope (v1)
Handwriting recognition beyond what PaddleOCR handles, e-signatures, real-time collaborative editing, mobile apps, SSO (planned for v2).

---

## 2. Architectural style

**Modular monolith API + separate async worker + in-process ML library.**

- **One FastAPI service** (`backend/`). Each domain module is self-contained (its own router, service, repository, schemas) and is discovered through a registry. Agents never edit each other's modules.
- **One worker process** (same codebase, different entrypoint) runs the document pipeline. Jobs come from a **PostgreSQL-backed queue** (`processing_jobs` claimed with `SELECT … FOR UPDATE SKIP LOCKED`). This needs no extra infrastructure. Redis/Celery can be swapped in later behind the `JobQueue` interface.
- **ML lives in a separate Python package** (`ml/`, installed as `intellidoc-ml`). It has **no dependency on FastAPI or the database**. It exposes pure functions/classes that follow typed contracts (`ml/intellidoc_ml/contracts.py`). This lets ML agents work and test in isolation with fixtures.
- **Frontend SPA** (`frontend/`). React + TypeScript + Vite. Feature-sliced folders, and API types are generated from the backend OpenAPI spec.

Why not microservices: ML models are large and share a process-level cache, the team is a set of parallel agents rather than separate ops teams, and the module/package boundaries give the same isolation without network overhead. Boundaries are drawn so that `ml/` could later become its own inference service with no API changes.

---

## 3. Component diagram

```
                          ┌────────────────────────────────────────────┐
                          │            Browser (React SPA)             │
                          │ Auth · Upload · Viewer · Review · Risk ·   │
                          │ Search · Chat · Dashboard · Admin          │
                          └───────────────┬───────────────┬────────────┘
                                REST/JSON │               │ SSE (job progress, chat stream)
                          ┌───────────────▼───────────────▼────────────┐
                          │          FastAPI API  (backend/app)        │
                          │ core: config · db · security · errors ·    │
                          │       module registry · event bus          │
                          │ modules: auth · users · documents · jobs · │
                          │   extraction · risk · search · genai ·     │
                          │   review · dashboard · audit · models      │
                          └──────┬──────────────┬───────────────┬──────┘
                                 │ SQLAlchemy   │ enqueue job   │ read index (search)
                    ┌────────────▼───┐   ┌──────▼─────────┐  ┌──▼──────────────┐
                    │  PostgreSQL 16 │◄──┤ Worker process │─►│ FAISS index     │
                    │  (data + queue │   │ (pipeline      │  │ (per-org files  │
                    │   + FTS)       │   │  orchestrator) │  │  on volume)     │
                    └────────────────┘   └──────┬─────────┘  └─────────────────┘
                                                │ calls (in-process)
                    ┌───────────────────────────▼──────────────────────────────┐
                    │                ML package  (ml/intellidoc_ml)            │
                    │ preprocessing · ocr(PaddleOCR) · classification(sklearn/ │
                    │ torch) · nlp(spaCy NER, fields) · embeddings(Sentence-   │
                    │ Transformers) · vector(FAISS) · risk(rules+IsolationForest│
                    │ +torch) · genai(Gemini/OpenAI providers, prompts)        │
                    └───────────────────────────┬──────────────────────────────┘
                                                │ HTTPS
                                   ┌────────────▼───────────┐
                                   │ Gemini / OpenAI APIs   │
                                   └────────────────────────┘
          Object storage: local volume (dev) / S3-compatible (prod) via `StorageBackend` interface
```

---

## 4. Processing pipeline

Every document runs through an ordered list of **stages**. Each stage is idempotent, records its own row in `job_stage_runs`, writes **only to its own tables**, and can be re-run by itself (e.g. "re-run risk only").

| # | Stage key | Owner (ML / backend) | Input | Output tables |
|---|-----------|----------------------|-------|---------------|
| 1 | `preprocess` | A3 / A2 | original file | `document_pages` (image path, native text flag, dimensions) |
| 2 | `ocr` | A3 / A2 | page images | `document_pages.ocr_json`, `document_pages.text` |
| 3 | `classify` | A4 / A4 | full text + layout features | `document_classifications` |
| 4 | `extract` | A4 / A4 | text, OCR blocks, doc type | `extracted_entities`, `extracted_fields` |
| 5 | `embed_index` | A6 / A6 | text | `document_chunks`, FAISS index |
| 6 | `risk` | A5 / A5 | fields, entities, text, history | `risk_assessments`, `risk_findings` |
| 7 | `summarize` | A7 / A7 | text, fields, risk | `document_summaries` |

Document status machine:

```
uploaded → queued → processing → (needs_review | completed)
                         └──────► failed  (retryable; last successful stage kept)
```

`needs_review` is set when classification confidence < `CLASSIFY_REVIEW_THRESHOLD` (default 0.70), any required field confidence < 0.60, or the risk level is `critical`.

**Stage plug-in mechanism** (how agents avoid touching a shared file): the orchestrator (A2) loads stages from `backend/app/pipeline/registry.py` (owned by A0, already lists all seven stage keys and their import paths). Each owning agent implements `backend/app/modules/<module>/stage.py` with a class that follows the `PipelineStage` protocol:

```python
class PipelineStage(Protocol):
    key: StageKey                 # e.g. "risk"
    depends_on: tuple[StageKey, ...]
    async def run(self, ctx: StageContext) -> StageResult: ...
```

`StageContext` gives the stage `document_id`, `org_id`, a DB session, a storage handle, the ML model cache, and a `progress(pct, message)` callback.

Progress events go to `job_stage_runs`, and the API turns them into an SSE stream at `GET /api/v1/jobs/{job_id}/events`.

---

## 5. Cross-cutting concerns

### 5.1 Multi-tenancy
- Every tenant-owned table has `org_id NOT NULL` with an index.
- Repositories must use `TenantScopedRepository` (in `core/`), which adds `org_id` to every query. Raw SQL on tenant tables is forbidden outside `core/`.
- FAISS: **one index file per org** (`/data/faiss/{org_id}.index`). This gives hard isolation and allows deletion per org.

### 5.2 Security
- JWT access token (15 min) + rotating refresh token (7 days, hashed in DB). Passwords use argon2id.
- RBAC through the `require_role(...)` dependency in `core/security.py`.
- Uploaded files are validated by magic bytes, stored with random names outside the web root, and served only through authorised streaming endpoints.
- LLM calls go through `genai` only. The `PIIRedactor` masks PII entities before sending when `LLM_REDACT_PII=true`. Every prompt/response hash is logged to `audit_logs`.
- Rate limiting on auth and upload endpoints (slowapi).

### 5.3 Events (in-process bus)
`core/events.py` provides `publish(event)` / `subscribe(event_type, handler)`. Modules talk to each other through events instead of importing each other's services:

| Event | Publisher | Typical subscribers |
|-------|-----------|---------------------|
| `document.uploaded` | documents | jobs (enqueue), audit |
| `document.stage_completed` | pipeline | dashboard cache, SSE |
| `document.completed` | pipeline | audit |
| `review.correction_saved` | review | models (feedback count), audit |
| `risk.finding_status_changed` | risk | audit, dashboard |

### 5.4 Observability
Structured JSON logs (structlog) with `request_id`, `org_id`, `document_id`, `stage`. Prometheus metrics at `/metrics` (stage latency, queue depth, model inference time). OpenTelemetry tracing hooks are optional.

### 5.5 Configuration
All config comes from env vars via `pydantic-settings` (`backend/app/core/config.py`, owned by A0). `.env.example` documents every key. ML config lives in `ml/intellidoc_ml/config.py` (a separate settings class with an `ML_` prefix).

### 5.6 Model lifecycle
`ml_models` table = registry. Artefacts are stored under `models/<name>/<version>/`. The worker loads the **active** version of each model at startup through `ModelCache`, and reloads it when it receives a `models.activated` event. Training scripts in `ml/training/` read feedback exports and write a new artefact plus a metrics JSON. Activation is a manual admin action through the API.

---

## 6. Deployment

```
docker-compose.yml
 ├─ postgres   (16, volume pgdata)
 ├─ api        (uvicorn app.main:app, 2+ replicas behind nginx in prod)
 ├─ worker     (python -m app.worker, N replicas; GPU optional)
 ├─ frontend   (vite dev in dev; nginx static in prod)
 └─ volumes: storage/, faiss/, models/
```

FAISS writes happen **only in the worker**. They are serialised per org with a Postgres advisory lock (`pg_advisory_xact_lock(hash(org_id))`). API replicas memory-map the index read-only and reload it when its mtime changes.

## 7. Key technology decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Queue | Postgres SKIP LOCKED | No new infra; transactional with document rows. |
| ORM / migrations | SQLAlchemy 2.0 async + Alembic | Typed, async, mature. |
| Validation | Pydantic v2 | Shared with FastAPI. |
| Embedding model | `sentence-transformers/all-MiniLM-L6-v2` (384-d) default; `multilingual-e5-base` (768-d) optional | Fast on CPU; multilingual upgrade path. |
| FAISS index | `IndexIDMap2(IndexFlatIP)` with normalised vectors; switch to `IVF1024,Flat` above 200k vectors | Exact search at small scale, scalable later. |
| NER | spaCy `en_core_web_trf` (fallback `en_core_web_sm`) + `EntityRuler` domain patterns + fine-tuned NER component | Strong base plus cheap domain rules. |
| Classifier | v1 TF-IDF + LogisticRegression (sklearn); v2 PyTorch MLP on sentence embeddings + layout features | Quick baseline, then a stronger model. |
| Risk | Rule engine (YAML) + IsolationForest (sklearn) + PyTorch text risk classifier → weighted fusion | Explainable rules plus learned signals. |
| LLM | `LLMProvider` protocol with Gemini and OpenAI adapters | Vendor-neutral. |
| Frontend state | TanStack Query (server state) + Zustand (UI state) | Small, standard. |
| UI kit | Tailwind CSS + shadcn/ui (Radix) | Accessible primitives; agents share one design system. |
| PDF viewer | `react-pdf` (pdf.js) with SVG bbox overlay | Highlight extracted fields and findings. |
