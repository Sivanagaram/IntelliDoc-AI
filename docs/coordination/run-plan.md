# Implementation run plan (3-agent mode)

This replaces the 12-agent ownership split in `ownership.yaml` for this build. The architecture docs (01–05) stay authoritative for behaviour.

## Ownership (strict: write only inside your tree)

| Owner | Writable paths |
|---|---|
| coordinator (A0) | `ml/intellidoc_ml/contracts.py`, root files (`README.md`, `CLAUDE.md`, `Makefile`, `scripts/run_dev.*`), `docs/architecture/**`, `docs/coordination/**` |
| ml-engineer | `ml/**` except `ml/intellidoc_ml/contracts.py`; `docs/modules/ml.md` |
| backend-engineer | `backend/**`; `docs/modules/backend.md` |
| frontend-engineer | `frontend/**`; `docs/modules/frontend.md` |
| anyone (new files only) | `docs/change-requests/CR-NNN-<agent>-<slug>.md`, `docs/coordination/status-<agent>.md` (own file only) |

## Environment (Windows 11, no Docker daemon, no system Postgres, no GPU, no LLM keys)
- Python: use **3.12** through uv (`uv venv -p 3.12`). The system Python 3.14 lacks paddle wheels.
  - `ml/.venv`: owned by ml-engineer.
  - `backend/.venv`: owned by backend-engineer. Installs `-e ../ml` (with the ML extras) for real runs. Unit tests may use a fake `MLService`.
  - Never install into another agent's venv.
- PostgreSQL 16: `pgserver` (pip) runs a real embedded Postgres. Data dir `data/pg/` (git-ignored). The backend dev launcher starts it. `DATABASE_URL` env overrides it when real Postgres is available.
- Node 24 / npm 11 for the frontend.
- No `GEMINI_API_KEY` / `OPENAI_API_KEY` is set. GenAI must implement real provider adapters **and** an `extractive` fallback (retrieval plus sentence selection, labelled `provider="extractive"`) used when no key is configured.

## Ports & URLs
- Backend API: `http://127.0.0.1:8000`, base path `/api/v1`, OpenAPI at `/openapi.json`. CORS allows `http://localhost:5173` and `http://127.0.0.1:5173`.
- Frontend dev server: `http://localhost:5173`. Vite proxies `/api` → `http://127.0.0.1:8000`.
- Data dirs (repo root `data/`): `data/pg`, `data/storage`, `data/faiss`, `data/models`.

## Integration boundaries
- **ML ↔ backend:** `ml/intellidoc_ml/contracts.py::MLService`, obtained via `intellidoc_ml.service.get_ml_service()`. `intellidoc_ml/__init__.py` and `contracts.py` must import nothing heavy.
- **Backend ↔ frontend:** `docs/architecture/04-api-contracts.md` is the contract. Use exact paths, field names, the error envelope, and cursor pagination `{items,next_cursor,total}`. The frontend hand-writes `frontend/src/shared/api/types.ts` from 04. The coordinator diffs it against the live `/openapi.json` at integration.

## Status reporting
Each agent keeps `docs/coordination/status-<agent>.md` updated with: done / in progress / blocked, deviations from the contract, and how to run and test its part.
