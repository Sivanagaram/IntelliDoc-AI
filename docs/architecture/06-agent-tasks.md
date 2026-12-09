# 06 — Agent-wise Development Plan

Twelve specialised agents. Each one owns a disjoint set of paths (see [02-folder-structure.md](02-folder-structure.md)). Phase 0 is done by A0 **alone**. After that, A1–A10 run **in parallel**. A11 runs continuously from Phase 1 onwards.

## Phases

```
Phase 0  Foundation (A0 only)  ── skeleton, contracts, schema, OpenAPI, CI, mocks fixtures
   │                              exit gate: `make check` green on empty skeleton; openapi.yaml frozen v1
   ▼
Phase 1  Parallel build (A1–A10) ── each agent against contracts + fixtures/mocks, no cross-agent edits
   │      A11: contract tests, integration harness
   │                              exit gate: each module's own tests green; contract tests green
   ▼
Phase 2  Integration (A11 leads; owners fix in their own files)
   │                              exit gate: E2E upload→risk→chat on fixture docs passes in docker compose
   ▼
Phase 3  Hardening ── accuracy evals, performance budget, security review, model training v2
```

Dependency graph (→ = needs the contract/output of; **contracts exist after Phase 0, so nobody blocks during Phase 1**):

```
A0 ─┬─► A1 auth ──────────────┐
    ├─► A2 docs/pipeline ─────┤ runtime integration only
    ├─► A3 OCR ───► A4 NLP ───┼─► A5 risk ─► A7 genai(explain)
    │              └► A6 search ┘     ▲
    │                 └───────────────┘ (near-dup, retriever)
    ├─► A8 FE shell ─► A9 FE documents
    │              └─► A10 FE insights
    └─► A11 QA
```
ML agents unblock each other through **golden fixtures** (`ml/tests/fixtures/`, made by A0): e.g. A4 develops against `fixtures/ocr/*.json` (PageOCR outputs) and does not wait for A3's real OCR.

---

## A0 — Platform Architect (Phase 0, then gatekeeper)

**Owns:** repo root files, `backend/pyproject.toml`, `backend/alembic/**` (0001), `backend/app/{main.py,worker.py,core/**,contracts/**,pipeline/registry.py}`, `backend/tests/{conftest.py,factories/}`, `ml/pyproject.toml`, `ml/intellidoc_ml/{__init__,config,contracts,registry}.py`, `ml/intellidoc_ml/utils/**`, `ml/training/common/**`, `ml/tests/fixtures/**`, `frontend/` config files, `frontend/src/shared/api/generated/**`, `frontend/src/shared/types/**`, `frontend/src/test/**`, `frontend/src/app/router.tsx` (initial), `docs/architecture/**`, `.claude/agents/**`.

**Tasks**
1. Scaffold all three projects with the full folder tree. Each module/feature gets empty `__init__.py`/`index.ts` stubs, so the registries already import everything.
2. Pin all dependencies (backend: fastapi, uvicorn, sqlalchemy[asyncio], asyncpg, alembic, pydantic-settings, python-jose/pyjwt, argon2-cffi, slowapi, structlog, prometheus-client, sse-starlette, python-multipart, python-magic, boto3; ml: paddleocr, paddlepaddle, pypdfium2, opencv-python-headless, python-docx, scikit-learn, torch, spacy, sentence-transformers, faiss-cpu, dateparser, phonenumbers, google-genai, openai, jinja2; frontend: react 18, react-router 6, @tanstack/react-query 5, zustand, tailwindcss, shadcn/radix, react-pdf, recharts, react-dropzone, zod, react-hook-form, msw, vitest, @testing-library/react, playwright, openapi-typescript).
3. `core/`: config, async DB session, base mixins, `TenantScopedRepository`, JWT utils + `get_current_user` + `require_role`, error envelope handlers, cursor pagination, event bus, `StorageBackend` (Local + S3), logging, metrics, `module_registry.py` (all 13 modules pre-listed; a missing router is skipped with a warning).
4. `contracts/`: enums, DTOs, `PipelineStage`/`StageContext`/`StageResult`, `services.py` protocols (from 04 §Internal service contracts).
5. Alembic `0001_initial_schema.py` implementing **all** of 03-database-schema.md, including enums, views, the audit trigger, and the seed of global risk rules (codes only; A5 fills definitions through its own seed migration).
6. `pipeline/registry.py` listing the 7 stages with their import paths.
7. `ml/intellidoc_ml/contracts.py` + `registry.py`. Golden fixtures: 30 synthetic docs (invoices, contracts, bank statements, IDs) as PDF + expected `PageOCR` JSON + expected classification/entities/fields + a search eval set.
8. `docs/architecture/openapi.yaml` hand-written from 04-api-contracts.md, plus `make gen-types` → `frontend/src/shared/api/generated/schema.ts`.
9. Frontend: Vite/TS/Tailwind/ESLint config, `router.tsx` with every route lazily imported from each feature's `index.ts` (placeholders), `nav.config.ts`, the vitest + MSW test harness.
10. `docker-compose.yml`, `.env.example`, `Makefile` (`dev`, `test`, `lint`, `typecheck`, `migrate`, `gen-types`, `check`), and a CI workflow (ruff, mypy, pytest, eslint, tsc, vitest).
11. Write `.claude/agents/*.md` and the root `CLAUDE.md`.

**Acceptance:** `docker compose up` boots API (with `/health` responding) + worker (idles on an empty queue) + frontend (shell with placeholder pages). `alembic upgrade head` succeeds. `make check` is green.

**Gatekeeper duties (Phases 1–3):** rule on change requests to contracts, schema, or deps (see §Change protocol), merge Alembic heads, regenerate TS types.

---

## A1 — Auth, Users, Org, Audit (backend)

**Owns:** `backend/app/modules/{auth,users,audit}/**`, `docs/modules/auth.md`.

1. Register (creates org + admin), login, refresh rotation with reuse detection (revoke the whole token family), logout.
2. argon2id hashing, login rate limit (5/min/IP), account lockout after 10 failures.
3. Users CRUD, role changes (admin cannot demote the last admin), invitations (token emailed through the `EmailSender` interface; the dev implementation logs the link).
4. Organization settings GET/PATCH with `OrgSettings` validation.
5. `AuditWriter` implementation + subscribers for every event in 01 §5.3. `GET /audit-logs` with filters.
6. Tests: auth flows, RBAC matrix (every role × every A1 endpoint), tenant isolation.

**Acceptance:** 100 % of the A1 endpoints in 04 §1 are implemented and pass contract tests. Token reuse detection is tested.

---

## A2 — Documents, Storage, Jobs, Pipeline Orchestrator (backend)

**Owns:** `backend/app/modules/{documents,jobs}/**`, `backend/app/pipeline/{orchestrator,queue,model_cache}.py`, `docs/modules/documents.md`.

1. Upload: multipart streaming to storage, magic-byte validation, size/page limits, SHA-256 dedup → `UploadResult`, publish `document.uploaded`, enqueue the job.
2. List/detail/patch/soft-delete, with filters and sort. File, page image (resized on the fly, cached), and pages endpoints.
3. `PostgresJobQueue`: claim with SKIP LOCKED, heartbeat, visibility timeout (stale lock > 10 min → requeue), exponential backoff, max attempts.
4. Orchestrator: resolves stages from `pipeline/registry.py`, honours `depends_on` and partial re-runs, writes `job_stage_runs`, handles status transitions (01 §4) including `needs_review` aggregation, isolates failures (summarize failure ≠ document failure), and supports graceful shutdown.
5. `ModelCache` with lazy loading and a `models.activated` hot-reload.
6. `preprocess` stage adapter (calls `intellidoc_ml.preprocessing`, persists `document_pages` + page images).
7. Jobs API + SSE stream (Postgres LISTEN/NOTIFY on the `job_events` channel → SSE).
8. `DocumentReader` and `JobScheduler` implementations. Retention purge job.
9. Tests: queue concurrency (2 workers, no double-claim), retry/backoff, a stage-failure matrix, upload edge cases (zip bomb, wrong MIME, 0 bytes, duplicate).

**Acceptance:** with stub stages (no-op classes) the full pipeline runs end-to-end and SSE streams every stage.

---

## A3 — Preprocessing & OCR (ML + stage)

**Owns:** `ml/intellidoc_ml/{preprocessing,ocr}/**`, `ml/tests/{preprocessing,ocr}/**`, `backend/app/modules/ocr/**`, `docs/modules/ocr.md`.

1. `Preprocessor`: PDF (pypdfium2) with native text-layer detection, images (multi-page TIFF), DOCX. Deskew/denoise/orientation.
2. `PaddleOCREngine` + PP-Structure layout. Reading order, normalised bboxes, confidence, language hint.
3. `ocr` stage: per-page OCR with progress, skips native pages, writes `document_pages.text/ocr_json/...`, and calls `DocumentReader.set_denormalised(full_text_tsv_from_pages=True)`.
4. OCR read endpoints (04 §4).
5. Benchmark script: CER/WER and seconds/page on the fixtures. CPU and GPU configs.

**Acceptance:** CER ≤ 5 % on clean fixtures and ≤ 10 % on noisy ones. Output matches the `PageOCR` contract, and the golden JSON fixtures validate against it.

---

## A4 — Classification, NER, Field Extraction, Review (ML + backend)

**Owns:** `ml/intellidoc_ml/{classification,nlp}/**`, `ml/training/{classification,ner}/**`, `ml/tests/{classification,nlp}/**`, `backend/app/modules/{extraction,review}/**`, `docs/modules/extraction.md`.

1. Synthetic data generator + the v1 sklearn calibrated classifier + training/eval scripts + a registered artefact `doc-classifier@1.0.0`.
2. spaCy pipeline with EntityRuler patterns, validators (IBAN mod-97, Luhn), normaliser, PII flagger.
3. Field schemas + extractors for invoice, receipt, purchase_order, bank_statement, contract (parties, effective_date, term, governing_law, renewal), id_document, insurance_claim. A generic extractor for `other`/`letter`.
4. `classify` and `extract` stages. The `ExtractionReader` implementation (incl. cross-document occurrence lookups for risk).
5. Extraction & review endpoints (04 §5). Corrections are written to `review_corrections`. A manual reclassification enqueues a re-run of `extract→summarize`. JSONL training export.
6. v2 PyTorch classifier (Phase 3).

**Acceptance:** macro-F1 ≥ 0.90 on the fixture test split, field F1 ≥ 0.85 on invoices, and ECE ≤ 0.05.

---

## A5 — Risk Engine (ML + backend)

**Owns:** `ml/intellidoc_ml/risk/**`, `ml/training/risk/**`, `ml/tests/risk/**`, `backend/app/modules/risk/**`, risk seed migration `NNNN_risk_seed_rules.py`, `docs/modules/risk.md`.

1. Rule DSL parser/validator/evaluator (no `eval`; JSON-schema validated), plus the default rule pack (05 §5.2).
2. IsolationForest anomaly detector with a feature builder, a global synthetic model, a per-org training script, and feature-deviation explanations.
3. PyTorch multi-label clause risk model, training on CUAD-mapped labels, threshold tuning.
4. Fusion + levels + severity floors. Template explanations.
5. `risk` stage. Its backend `HistoryLookup` adapter uses `ExtractionReader` + `Retriever.near_duplicates`. It persists the assessment and findings, updates the denormalised document risk, and sets `needs_review` on critical.
6. Risk endpoints (04 §6), including rule dry-run testing.

**Acceptance:** every default rule has a positive and a negative fixture test. The anomaly model reaches AUC ≥ 0.85 on synthetic injected anomalies. The text model reaches precision ≥ 0.8 per label at the chosen threshold. Same input → same score (determinism test).

---

## A6 — Embeddings, Vector Search, Model Registry (ML + backend)

**Owns:** `ml/intellidoc_ml/{embeddings,vector}/**`, `ml/tests/{embeddings,vector}/**`, `backend/app/modules/{search,models_registry}/**`, `docs/modules/search.md`.

1. Layout-aware chunker. Sentence-Transformers encoder wrapper (batching, device selection, e5 prefixes).
2. `FaissStore`: per-org index, atomic save, locks, mmap read + reload, remove, IVF auto-migration.
3. Hybrid retrieval with RRF + an optional cross-encoder re-rank.
4. `embed_index` stage (idempotent: removes old ids for the document before adding new ones).
5. `/search`, `/documents/{id}/similar`, `/search/reindex`, and the `Retriever` (+ `near_duplicates`) implementations.
6. Model registry endpoints + `scripts/register_model.py`. Activation publishes `models.activated`.

**Acceptance:** Recall@10 ≥ 0.85 on the eval set, P95 < 500 ms at 100k chunks, and a tenant isolation test (an org-B query never returns org-A ids).

---

## A7 — Generative AI (ML + backend)

**Owns:** `ml/intellidoc_ml/genai/**`, `ml/tests/genai/**`, `backend/app/modules/genai/**`, `docs/modules/genai.md`.

1. `LLMProvider` adapters for Gemini and OpenAI (streaming, JSON-schema output, retries, fallback), plus a `FakeProvider` for tests.
2. PII redaction/re-hydration. Versioned prompt templates.
3. Summarizer (map-reduce) + the `summarize` stage (non-fatal on failure).
4. RAG chat: sessions, history condensation, citation parsing/validation, SSE streaming, message feedback.
5. Risk-finding explanation endpoint. Field-extraction LLM fallback callable (exposed to A4 through `app/contracts/services.py::FieldFallback`).
6. Token budget enforcement per org. Audit log entry per call.

**Acceptance:** all tests pass with `FakeProvider` (no network in CI). Citations always point to retrieved chunks (property test). A redaction test confirms no raw PII reaches the provider when `redact_pii=true`.

---

## A8 — Frontend Shell, Design System, Auth & Admin

**Owns:** `frontend/src/{main.tsx,app/**}` (after A0 hand-off), `frontend/src/shared/{api/client.ts,api/sse.ts,ui/**,hooks/**,lib/**}`, `frontend/src/features/{auth,admin}/**`, `frontend/public/**`.

1. App shell: sidebar/topbar, responsive layout, dark mode, toasts, error boundary, 404.
2. API client: auth header, silent refresh with a single in-flight refresh promise, error envelope → `ApiError`, typed with the generated schema. A typed SSE helper.
3. Design system in `shared/ui`: Button, Input, Select, Dialog, Sheet, Tabs, Badge, **RiskBadge**, **StatusBadge**, **ConfidenceBar**, DataTable (server-side pagination/sort), EmptyState, Skeleton, FileIcon, KPI Tile. A Storybook-like `/dev/ui` route in dev.
4. Auth pages (login, register, accept invite), ProtectedRoute + role gating (`<RequireRole>`).
5. Admin: users & invitations, org settings (LLM provider, redaction, thresholds), model registry, audit log viewer, job queue monitor.

**Acceptance:** the design system components are published before A9/A10 need them (target: Phase 1 midpoint), with tests. Lighthouse a11y ≥ 90.

---

## A9 — Frontend Documents, Viewer, Review

**Owns:** `frontend/src/features/{documents,viewer,review}/**`.

1. Upload: drag-and-drop batch upload, per-file progress, duplicate/rejected states. Live job progress via SSE (stage stepper).
2. Document list: filters (status, type, risk, tags, date), search box, server-side pagination, bulk reprocess/delete.
3. Viewer: react-pdf/image pages, zoom, page thumbnails, **bbox overlay layer** (OCR lines, entities, fields, risk evidence, chat citation highlight via the `?page&hl=` query). Side panel tabs: Summary · Fields · Entities · Risk (read-only list linking to the risk feature route) · Text.
4. Review: queue with reasons, inline field correction (click a field → highlight its bbox → edit), add/remove entity by drawing a box, reclassify, complete review. Keyboard shortcuts.

**Acceptance:** works entirely against MSW mocks in Phase 1. Vitest coverage ≥ 70 %. The viewer renders 50 pages smoothly (virtualised).

---

## A10 — Frontend Insights: Risk, Search, Chat, Dashboard (+ dashboard backend)

**Owns:** `frontend/src/features/{risk,search,chat,dashboard}/**`, `backend/app/modules/dashboard/**`.

1. Dashboard backend endpoints (04 §9) on top of the `v_*` views. Tests.
2. Dashboard UI: KPI tiles, risk distribution, risk trend, top findings, pipeline health (admin).
3. Risk: findings table (filters, bulk confirm/dismiss), finding detail with evidence snippets + "open in viewer" deep link + an LLM explain button, rules list/editor (JSON DSL editor with validate + dry-run against a selected document).
4. Search: query bar with mode toggle, filters, result cards with highlighted snippets, "similar documents".
5. Chat: sessions sidebar, scope picker (all docs / selected docs), streaming answers, inline `[n]` citation chips → viewer deep links, thumbs feedback.

**Acceptance:** works against MSW mocks in Phase 1. Streaming chat is handled correctly (abort, error, reconnect). Charts are accessible (table fallback).

---

## A11 — QA, Integration & Contract Testing

**Owns:** `e2e/**`, `backend/tests/integration/**`, `docs/qa/**`.

1. Contract tests: schemathesis against the running API, using `openapi.yaml`. An OpenAPI diff check between the generated spec and `openapi.yaml` in CI.
2. Integration tests: the full pipeline on the 30 fixture docs in docker compose, with assertions on DB state per stage.
3. Playwright E2E: register → upload invoice → watch progress → review a field → see risk findings → search → ask chat → follow citation.
4. Load test (locust): 20 concurrent uploads, search P95.
5. Security checks: tenant isolation sweep (every GET with an id from another org must return 404), auth bypass attempts, upload fuzzing, a basic prompt-injection suite.
6. Files bug reports in `docs/qa/issues/<module>-NNN.md` addressed to the owning agent. **A11 never fixes code in other agents' paths.**

---

## Change protocol (keeps agents out of each other's files)

1. **Need a contract/schema/dependency change?** Create `docs/change-requests/CR-NNN-<agent>-<slug>.md` (template: motivation, exact diff proposed, affected agents). Continue with a local workaround or mock in the meantime.
2. A0 reviews it, applies the change to the shared files, bumps the `openapi.yaml` `info.version` (minor = additive, major = breaking), regenerates types, and notes the change in `docs/architecture/CHANGELOG.md`.
3. Breaking changes need sign-off from every affected owner (recorded in the CR).
4. **Need something from another module?** Use only its `service.py` protocol or its events. If the capability is missing, file a CR naming the owner. Do not implement it yourself.
5. **Found a bug in someone else's code?** File `docs/qa/issues/<module>-NNN.md`. Don't patch it.

## Definition of Done (every agent, every task)
- Code only in owned paths. `git diff --name-only` is checked against the ownership map by the CI script `scripts/check_ownership.py` (A0).
- Tests for new logic, all green. `ruff` + `mypy --strict` (backend/ml), `eslint` + `tsc --noEmit` (frontend) clean.
- Public behaviour matches `openapi.yaml` / `contracts.py`.
- `docs/modules/<module>.md` updated: what was built, config keys, known limitations.
