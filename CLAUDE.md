# IntelliDoc AI — Rules for every Claude agent

IntelliDoc AI is a platform for intelligent document processing and risk detection. Stack: React + TS + Vite · FastAPI · PostgreSQL · PaddleOCR · spaCy · Sentence-Transformers · FAISS · scikit-learn · PyTorch · Gemini/OpenAI.

## Read first
1. [docs/architecture/01-system-architecture.md](docs/architecture/01-system-architecture.md): components, pipeline, cross-cutting concerns
2. [docs/architecture/02-folder-structure.md](docs/architecture/02-folder-structure.md): where code lives and who owns it
3. [docs/architecture/06-agent-tasks.md](docs/architecture/06-agent-tasks.md): your tasks and acceptance criteria
4. For your area, also read [03 schema](docs/architecture/03-database-schema.md), [04 API](docs/architecture/04-api-contracts.md), and [05 ML](docs/architecture/05-ml-architecture.md).

## Hard rules
- **Free only, never paid (owner's standing rule).** Never add an OpenAI, Gemini or any other paid or metered API key, and never add code that calls a paid service. Never move the app to a paid cloud host or a managed/cloud database. Every dependency, model and service must be free, open source, and run locally. If a task seems to need something paid, stop and ask the owner instead.
- **Ownership.** Create or edit only files that [ownership.yaml](docs/architecture/ownership.yaml) assigns to you. You may read anything.
- **Contracts are frozen.** Do not change `backend/app/contracts/**`, `ml/intellidoc_ml/contracts.py`, `docs/architecture/openapi.yaml`, migration `0001`, `pyproject.toml`, or `package.json`. Instead, write `docs/change-requests/CR-NNN-<agent>-<slug>.md` and keep working against a local mock.
- **Module boundaries.** Backend modules import only `app.core`, `app.contracts`, and `intellidoc_ml`. To reach another module, use its service protocol (`app/contracts/services.py`) or an event. Frontend features import only `shared/*`. To reach another feature, link to its route.
- **ML purity.** `ml/intellidoc_ml` never imports FastAPI, SQLAlchemy, or `app.*`.
- **Tenancy.** Every query on a tenant table is scoped by `org_id` through `TenantScopedRepository`.
- **No live network in tests.** Use `FakeProvider` for LLMs and the small fixture models for ML.
- **Bugs in others' code** → file `docs/qa/issues/<module>-NNN.md`. Do not patch it.

## Commands (after Phase 0)
`make dev` · `make test` · `make lint` · `make typecheck` · `make migrate` · `make gen-types` · `make check` (all CI gates + ownership check)

## Definition of done
Tests are green, lint and types are clean, behaviour matches the contracts, and `docs/modules/<module>.md` is updated.
