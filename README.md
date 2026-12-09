# IntelliDoc AI

IntelliDoc AI is an intelligent document processing and risk detection platform. It covers OCR, document classification, entity and field extraction, ML risk scoring (rules + anomaly detection + clause model), hybrid semantic search, and grounded RAG Q&A with citations.

**Stack:** React 18 + TypeScript + Vite · FastAPI · PostgreSQL 16 · PaddleOCR · spaCy · Sentence-Transformers · FAISS · scikit-learn · PyTorch · Gemini / OpenAI

## Run it (Windows, PowerShell 7+)

**Prerequisites:** [uv](https://docs.astral.sh/uv/getting-started/installation/) and Node.js 20+. You don't need Docker or a PostgreSQL install; the backend runs an embedded PostgreSQL 16.

```powershell
# 1. one-time setup (Python 3.12 venvs, ML + backend deps, frontend packages)
pwsh -File scripts/setup.ps1

# 2. start everything (opens a backend window and a frontend window, then the browser)
pwsh -File scripts/run_dev.ps1
```

Open **http://localhost:5173**, register an organisation (you become its admin), and upload files from `ml/samples/` to watch the pipeline run.
To stop, press **Ctrl+C** in each window. The backend window shuts the worker and PostgreSQL down cleanly.

### Manual commands (any OS)
```bash
# backend: embedded Postgres + migrations + API on :8000 + pipeline worker
cd backend
.venv/Scripts/python scripts/dev.py          # Linux/macOS: .venv/bin/python scripts/dev.py
#   --keep-db         leave Postgres running on exit
#   --no-worker       API only (then run: python -m app.worker)
#   DATABASE_URL=postgresql+asyncpg://user:pw@host:5432/intellidoc   use your own Postgres instead

# frontend: Vite dev server on :5173 (proxies /api -> :8000)
cd frontend
npm run dev
```
To stop an embedded Postgres that was left running: `backend/.venv/Scripts/python backend/scripts/pg_stop.py`.

### Configuration
Copy `backend/.env.example` to `backend/.env`; it is loaded automatically. Settings that matter:
- **No API keys, by project rule.** The app uses only free, local AI. Summaries and chat use the local **extractive** method (sentences chosen from your documents, labelled `extractive`). Leave `GEMINI_API_KEY` / `OPENAI_API_KEY` unset; those connectors stay switched off.
- `JWT_SECRET`: **required outside dev**. The app refuses to start with the default secret when `ENVIRONMENT` isn't `dev`/`test`.
- `ML_OCR_LANG` (default `en`), `ML_DATA_DIR` (default `<repo>/data`).

## Tests
```bash
cd ml       && .venv/Scripts/python -m pytest -q                     # ML (real models, offline)
cd backend  && .venv/Scripts/python -m pytest tests -q               # API + pipeline (real Postgres, fake ML)
cd frontend && npm test -- --run && npm run lint && npm run build    # UI
```

## Layout
| Path | What |
|---|---|
| `ml/` | `intellidoc_ml` package: preprocessing, OCR, classification, NLP, embeddings/FAISS, risk, GenAI, training scripts, `samples/` |
| `backend/` | FastAPI modular monolith (`app/modules/*`), Postgres job queue + 7-stage pipeline worker, Alembic migrations |
| `frontend/` | React app (feature-sliced: dashboard, documents, viewer, review, risk, search, chat, admin) |
| `data/` | runtime data (git-ignored): `pg/`, `storage/`, `faiss/`, `models/` (trained artefacts) |
| `docs/architecture/` | design: system, folders, DB schema, API contracts, ML architecture, agent plan |
| `docs/modules/` | per-module implementation notes (`ml.md`, `backend.md`, `frontend.md`) |
| `docs/coordination/` | build/QA status and the final QA report |

Agent definitions are in [.claude/agents/](.claude/agents/), and the rules for agents are in [CLAUDE.md](CLAUDE.md).
