# 02 — Folder Structure & File Ownership

Every path has exactly **one owning agent** (shown in `[brackets]`). An agent may **create and modify only files it owns**. It may **read** anything. A0 creates the skeleton (empty packages, registries, contracts, configs) before the other agents start, so no agent ever needs to edit a shared file.

Agent IDs: A0 Platform · A1 Auth · A2 Documents & Pipeline · A3 OCR · A4 NLP/Classification · A5 Risk · A6 Search/Embeddings · A7 GenAI · A8 FE Shell · A9 FE Documents · A10 FE Insights · A11 QA/Integration.

## Repository root

```
IntelliDoc-AI/
├── CLAUDE.md                         [A0] rules every agent must follow
├── README.md                         [A0]
├── docker-compose.yml                [A0]
├── .env.example                      [A0]
├── Makefile                          [A0] dev, test, lint, migrate, gen-types
├── .github/workflows/ci.yml          [A0]
├── .claude/agents/*.md               [A0] subagent definitions
├── docs/
│   ├── architecture/                 [A0] these design docs
│   └── modules/<module>.md           [owner of module] implementation notes
├── backend/
├── ml/
├── frontend/
├── e2e/                              [A11]
└── data/                             (git-ignored) storage/, faiss/, models/
```

## Backend (`backend/`)

```
backend/
├── pyproject.toml                    [A0] all deps pinned upfront; request changes from A0
├── alembic.ini                       [A0]
├── alembic/
│   ├── env.py                        [A0]
│   └── versions/
│       ├── 0001_initial_schema.py    [A0] full schema from 03-database-schema.md
│       └── NNNN_<module>_*.py        [module owner] later additive changes only (see rule M-3)
├── app/
│   ├── main.py                       [A0] app factory; mounts routers from registry
│   ├── worker.py                     [A0] worker entrypoint → pipeline.orchestrator
│   ├── core/                         [A0] ── shared kernel; read-only for others
│   │   ├── config.py                 settings (pydantic-settings)
│   │   ├── db.py                     async engine, session dependency, Base
│   │   ├── models_base.py            UUIDPk, TimestampMixin, TenantMixin
│   │   ├── repository.py             TenantScopedRepository[T]
│   │   ├── security.py               JWT encode/decode, get_current_user, require_role
│   │   ├── errors.py                 AppError hierarchy + exception handlers (error envelope)
│   │   ├── pagination.py             Page[T], cursor helpers
│   │   ├── events.py                 in-process event bus + event dataclasses
│   │   ├── storage.py                StorageBackend protocol, LocalStorage, S3Storage
│   │   ├── logging.py                structlog setup
│   │   ├── metrics.py                Prometheus registry
│   │   └── module_registry.py        MODULES list → (router import path, prefix, tags)
│   ├── contracts/                    [A0] ── cross-module Pydantic DTOs + enums
│   │   ├── enums.py                  DocumentStatus, DocType, RiskLevel, Role, StageKey …
│   │   ├── documents.py              DocumentRef, PageRef  (read models other modules may use)
│   │   └── pipeline.py               PipelineStage protocol, StageContext, StageResult
│   ├── pipeline/
│   │   ├── registry.py               [A0] STAGES: ordered stage key → "app.modules.x.stage:Cls"
│   │   ├── orchestrator.py           [A2] runs stages, retries, status transitions
│   │   ├── queue.py                  [A2] PostgresJobQueue (SKIP LOCKED)
│   │   └── model_cache.py            [A2] lazy-load + hot-reload active ML models
│   └── modules/
│       ├── auth/                     [A1] router.py, service.py, schemas.py, models.py, repository.py, tests/
│       ├── users/                    [A1] users, orgs, invitations
│       ├── audit/                    [A1] audit log write API + event subscribers
│       ├── documents/                [A2] upload, CRUD, file/page streaming
│       │   └── stage_preprocess.py   [A2] wraps ml.preprocessing  (stage 1)
│       ├── ocr/                      [A3] stage.py (stage 2), router (page OCR read endpoints)
│       ├── jobs/                     [A2] job status, SSE events, re-run endpoints
│       ├── extraction/               [A4] classification + entities + fields; stage_classify.py, stage_extract.py
│       ├── review/                   [A4] corrections endpoints, feedback export
│       ├── risk/                     [A5] stage.py, rules CRUD, findings
│       ├── search/                   [A6] stage.py (embed_index), hybrid search API
│       ├── genai/                    [A7] stage.py (summarize), chat/RAG, explain-risk
│       ├── dashboard/                [A10-BE*] aggregates (read-only SQL views)
│       └── models_registry/          [A6] ml_models registry endpoints (activate, list)
└── tests/
    ├── conftest.py                   [A0] test DB, factories base, auth helpers
    ├── factories/                    [A0] base factories; modules add their own under modules/<m>/tests
    └── integration/                  [A11]
```

\* The `dashboard` backend module is owned by **A10**, the agent that consumes it, so the endpoint and the UI evolve together. It contains only read-only aggregate queries.

### Module internal layout (every backend module)

```
modules/<name>/
├── __init__.py
├── router.py        APIRouter named `router` (picked up by core/module_registry.py)
├── schemas.py       Pydantic request/response models (public API of the module)
├── models.py        SQLAlchemy ORM models for tables this module owns
├── repository.py    data access (extends TenantScopedRepository)
├── service.py       business logic; the only thing other modules may call (prefer events)
├── stage*.py        optional pipeline stage implementation(s)
├── events.py        optional event subscribers (registered in __init__.py on import)
└── tests/           unit + API tests for this module
```

**Cross-module rules**
- **M-1** A module may import from `app.core`, `app.contracts`, and the `intellidoc_ml` package only. It must not import another module's `models.py`, `repository.py`, or `router.py`.
- **M-2** If a module needs another module's data, it either (a) reads through the other module's `service.py` public functions listed in [04-api-contracts.md §Internal service contracts](04-api-contracts.md#internal-service-contracts), or (b) subscribes to an event.
- **M-3** Schema changes after `0001` are **additive only** (new tables/columns, nullable or with defaults). The migration file is named `NNNN_<module>_<desc>.py` and `down_revision` is the current head. A0 merges heads if two agents race.

## ML package (`ml/`)

```
ml/
├── pyproject.toml                         [A0] package `intellidoc-ml`, extras: ocr, nlp, torch, genai
├── intellidoc_ml/
│   ├── __init__.py                        [A0]
│   ├── config.py                          [A0] MLSettings (ML_ prefix)
│   ├── contracts.py                       [A0] dataclasses + Protocols for every ML component
│   ├── registry.py                        [A0] component name → factory import path
│   ├── utils/                             [A0] text normalisation, bbox math, timing
│   ├── preprocessing/                     [A3] pdf_raster.py, image_ops.py (deskew/denoise), docx.py
│   ├── ocr/                               [A3] paddle_engine.py, layout.py, postprocess.py
│   ├── classification/                    [A4] features.py, sklearn_baseline.py, torch_model.py, predictor.py
│   ├── nlp/                               [A4] spacy_pipeline.py, patterns/*.jsonl, field_extractors/<doctype>.py, pii.py
│   ├── embeddings/                        [A6] encoder.py, chunker.py
│   ├── vector/                            [A6] faiss_store.py, hybrid.py (score fusion)
│   ├── risk/                              [A5] rules/engine.py, rules/default_rules.yaml, anomaly.py, text_risk_model.py, fusion.py, explain.py
│   └── genai/                             [A7] providers/{base,gemini,openai}.py, prompts/*.jinja, rag.py, redaction.py, summarizer.py
├── training/
│   ├── classification/                    [A4] train_baseline.py, train_torch.py, eval.py
│   ├── ner/                               [A4] train_spacy_ner.py, config.cfg
│   ├── risk/                              [A5] train_anomaly.py, train_text_risk.py, eval.py
│   └── common/                            [A0] dataset loaders for feedback exports, metrics writer
├── tests/
│   ├── fixtures/                          [A0] sample docs (synthetic), golden outputs
│   └── <component>/                       [component owner]
└── notebooks/                             [any ML agent, own subfolder only]
```

## Frontend (`frontend/`)

Feature-sliced design. `app/` and `shared/` are infrastructure. `features/*` are independent verticals.

```
frontend/
├── package.json                      [A0] all deps pinned upfront
├── vite.config.ts · tsconfig*.json · tailwind.config.ts · eslint/prettier   [A0]
├── index.html                        [A0]
├── public/                           [A8]
└── src/
    ├── main.tsx                      [A8]
    ├── app/                          [A8]
    │   ├── App.tsx                   providers (QueryClient, Theme, Auth, Toaster)
    │   ├── router.tsx                [A0 creates, A8 owns] all routes pre-declared, lazy-import each feature's `index.ts`
    │   ├── layout/                   AppShell, Sidebar, Topbar, ProtectedRoute
    │   └── nav.config.ts             sidebar items (pre-declared by A0)
    ├── shared/
    │   ├── api/
    │   │   ├── generated/            [A0] openapi-typescript output (never hand-edit; `make gen-types`)
    │   │   ├── client.ts             [A8] fetch wrapper, auth header, refresh, error envelope → ApiError
    │   │   └── sse.ts                [A8] typed EventSource helper
    │   ├── ui/                       [A8] design system (shadcn components, DataTable, RiskBadge, EmptyState …)
    │   ├── hooks/                    [A8] useDebounce, usePagination, useAuth
    │   ├── lib/                      [A8] formatters, date, bbox utils
    │   └── types/                    [A0] hand-written shared domain types not in OpenAPI (e.g. UI enums)
    ├── features/
    │   ├── auth/                     [A8] login, register, accept invite, profile
    │   ├── admin/                    [A8] users, org settings, model registry page
    │   ├── documents/                [A9] upload (dropzone, batch), list, filters, job progress
    │   ├── viewer/                   [A9] PDF/image viewer + bbox overlay, entities/fields side panel
    │   ├── review/                   [A9] review queue, correction forms
    │   ├── risk/                     [A10] risk overview, findings table, finding detail, rules editor
    │   ├── search/                   [A10] semantic search page, result cards
    │   ├── chat/                     [A10] RAG chat (streaming), citations → viewer deep-link
    │   └── dashboard/                [A10] KPI tiles, charts
    └── test/                         [A0] vitest setup, MSW server, render helpers
```

### Feature internal layout

```
features/<name>/
├── index.ts          public exports: route components ONLY (consumed by app/router.tsx)
├── api.ts            TanStack Query hooks wrapping shared/api/client + generated types
├── components/
├── pages/
├── store.ts          optional Zustand slice (feature-local)
├── mocks/handlers.ts MSW handlers so the feature works before the backend is ready
└── __tests__/
```

**Frontend rules**
- **F-1** A feature may import from `shared/*` and `app/layout` hooks only. It must never import another feature. The one exception is deep links, which use **route URLs** (e.g. chat citations navigate to `/documents/:id?page=3&hl=chunk_id`).
- **F-2** If a feature needs a new shared UI component, it builds it locally first and asks A8 to promote it into `shared/ui`.
- **F-3** No hand-written API types. Types come from `shared/api/generated`. Before the backend exists, features develop against MSW mocks typed with the generated types, which are produced from the contract-first OpenAPI file `docs/architecture/openapi.yaml`.
