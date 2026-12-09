# Backend (FastAPI modular monolith + pipeline worker)

Owner: backend-engineer. Contract: `docs/architecture/04-api-contracts.md`. Schema: `03-database-schema.md`.

## Layout
```
backend/
  pyproject.toml            uv / Python 3.12; deps incl. pgserver (embedded Postgres for dev/tests)
  alembic.ini, alembic/env.py, alembic/versions/0001_initial_schema.py   (ALL tables/enums/indexes/views + audit trigger)
                            alembic/versions/0002_risk_features_ocr_task.py (risk_assessments.features jsonb; model_task += 'ocr')
  app/main.py               app factory; mounts routers under /api/v1 (+ /health at root); CORS; request-id + error middleware
  app/worker.py             `python -m app.worker`
  app/core/                 config, db, errors (envelope), security (argon2id, JWT, RBAC, rate limit), pagination,
                            events (in-process bus), storage (LocalStorage -> data/storage), logging (structlog),
                            sse, idempotency, ml (MLService accessor), pgdev (pgserver helpers), startup, module_registry
  app/contracts/            enums (mirrors PG enums), dto (DocumentSummary, SummaryOut), pipeline (StageContext/Result)
  app/pipeline/             queue.py (SKIP LOCKED), orchestrator.py, registry.py, model_cache.py
  app/modules/<m>/          router, schemas, models, service (+ stage*.py, repository via TenantScopedRepository)
      auth users audit documents jobs ocr extraction review risk search models_registry genai dashboard health
  scripts/dev.py            dev launcher;  scripts/pg_stop.py  stop embedded Postgres
  tests/                    pytest + httpx AsyncClient vs real Postgres (pgserver temp dir) + FakeMLService
```

## Commands (run from `backend/`)
```bash
uv venv -p 3.12 .venv
uv pip install --python .venv -e ".[dev]"
uv pip install --python .venv -e ../ml --no-deps          # contracts only (enough for tests)
uv pip install --python .venv -e "../ml[all]"             # real ML for live runs
.venv/Scripts/python -m pytest tests -q                    # starts its own throwaway Postgres
.venv/Scripts/python scripts/dev.py                        # pgserver(data/pg) -> create DB -> alembic upgrade head ->
                                                           #   worker as a child process (python -m app.worker) + uvicorn :8000
.venv/Scripts/python scripts/dev.py --embedded-worker      # opt-in: worker loop inside the API process (can starve the API
                                                           #   event loop while heavy models load; not recommended)
.venv/Scripts/python scripts/dev.py --no-worker            # API only (run python -m app.worker yourself)
.venv/Scripts/python scripts/dev.py --migrate-only
.venv/Scripts/python scripts/dev.py --keep-db              # leave the embedded Postgres running on exit
.venv/Scripts/python scripts/pg_stop.py                    # stop the embedded Postgres if it is still up
```
`DATABASE_URL=postgresql+asyncpg://user:pw@host:5432/intellidoc` overrides pgserver. Other env keys: see
`app/core/config.py` (`JWT_SECRET`, `STORAGE_DIR`, `WORKER_EMBEDDED`, `MAX_UPLOAD_MB`, `RATE_LIMIT_*`, ...).

### Embedded Postgres lifecycle (`app/core/pgdev.py::ensure_embedded_pg`, `scripts/dev.py`)
- **Reuse:** a postmaster already running for `data/pg` (valid `postmaster.pid`, live process, `SELECT 1` OK) is reused. If it is still in crash recovery, dev.py waits for it. dev.py leaves a server it did not start running on exit.
- **Unclean stop:** pgserver's `pg_ctl -w start` has a fixed 10 s timeout. dev.py tolerates it and polls readiness (port from `postmaster.pid` line 4) for up to `--db-ready-timeout` (180 s), logging progress every 10 s.
- **Process group:** on Windows, the postmaster is started from a helper in its own process group, so Ctrl+C/CTRL_BREAK doesn't hit it directly.
- **Exit:** on normal exit, Ctrl+C or SIGBREAK, dev.py stops the worker child first, then Postgres (`pg_ctl stop -m fast`), unless `--keep-db` is given or the server was pre-existing. `scripts/pg_stop.py` does the same stop manually.

## GenAI redaction (ML contract v1.1)
- ML owns PII redaction. The backend passes **raw** text/chunks plus `redact=<org settings.redact_pii>` to every `summarize`, `answer`, `answer_stream` and `explain_finding` call: the summarize stage, summary regenerate (incl. `risk_explanation`), explain, and chat (plain and SSE).
- The provider is resolved with `ml.resolve_provider()`.
- Audit `llm.call.metadata.redacted` = `redact_pii AND provider is external` (anything but `extractive`). `redact_requested` records the org setting.

## Model hot-reload
- `POST /models/{id}/activate` flips the registry row, then calls `ml.reload_model(name, version)` in the API process.
  - If the reload fails, the transaction is rolled back (the previous version stays active) and the call returns **409 `MODEL_RELOAD_FAILED`** with `details.error`. ML unavailable returns 503 `ML_UNAVAILABLE`.
  - On success it emits `pg_notify('models_activated', …)` and publishes `models.activated`.
- The worker runs `ModelSync.check()` (`app/pipeline/model_cache.py`) before claiming jobs, every `WORKER_MODEL_SYNC_SECONDS`. It compares the registry's active versions with what it has loaded and reloads any difference. A failed reload is logged once and not retried in a loop.
- The API and the worker also align at startup.

## Retention hard-delete
`app/modules/documents/retention.py::purge_expired`:
- **Schedule:** run by the worker every `RETENTION_PURGE_INTERVAL_MINUTES` (0 = off) and manually via `scripts/purge.py [--dry-run]`.
- **Selection:** soft-deleted documents whose `deleted_at` is older than their org's `settings.retention_days` (default 30).
- **Per document,** in its own transaction (`FOR UPDATE SKIP LOCKED`):
  1. `ml.index_remove(org_id, faiss_ids)`.
  2. Delete the per-document storage directory (original, page PNGs, sidecars) and the doc vector.
  3. `DELETE` the row (everything cascades).
  4. Audit `document.purged` with counts.
- **Safety:** idempotent. Documents with FAISS ids are skipped (kept for the next run) when ML is unavailable.

## Metrics (Prometheus)
- `GET /metrics` on the API is loopback-only by default; set `METRICS_TOKEN` to require `Authorization: Bearer <token>`. The worker exports on `WORKER_METRICS_HOST:WORKER_METRICS_PORT` (default 127.0.0.1:9101; 0 disables).
- Series:
  - `intellidoc_http_requests_total{method,route,status}` and `intellidoc_http_request_duration_seconds{method,route}` (route = template, e.g. `/api/v1/documents/{document_id}`)
  - `intellidoc_pipeline_stage_duration_seconds{stage,status}`
  - `intellidoc_pipeline_jobs_total{outcome}` (succeeded / failed / retry / cancelled)
  - `intellidoc_queue_depth`
  - `intellidoc_ml_call_duration_seconds{fn}`
  - `intellidoc_llm_calls_total{provider,purpose}`
  - `intellidoc_documents_purged_total`

## Configuration & secrets
- Every key is documented in `backend/.env.example`. `backend/.env` is read by pydantic-settings and is also exported into `os.environ` at API, worker and dev.py startup, without overriding real env vars, so the ML package sees `GEMINI_API_KEY`, `ML_DATA_DIR`, etc. `backend/.gitignore` excludes `.env`.
- **Startup guard** (`app/core/config.py::check_security_config`, called in the API lifespan and at worker start):
  - Outside `ENVIRONMENT` ∈ {dev, test}, startup **refuses** with `InsecureConfigError` if `JWT_SECRET` is the built-in default or shorter than 32 chars.
  - In dev/test it logs one `insecure_jwt_secret` warning.

## Type checking
`mypy app` uses the `[tool.mypy]` config in pyproject: py3.12, ignore_missing_imports, the pydantic plugin, and warn_unused_ignores. It is clean, with no `type: ignore` left in `app/`. Repository and pagination helpers are generic over the row shape (`Select[*Ts]`).

## Auth brute-force protection
- **Per-IP sliding-window limits** (in-process, per minute, configurable): login 5/IP (`RATE_LIMIT_LOGIN_PER_MINUTE`) and 5 per IP+email (`RATE_LIMIT_LOGIN_EMAIL_PER_MINUTE`); register + invitation accept 10/IP (`RATE_LIMIT_REGISTER_PER_MINUTE`); refresh 30/IP (`RATE_LIMIT_REFRESH_PER_MINUTE`); upload 30/IP. Over the limit → 429 `RATE_LIMITED` with `details.retry_after_seconds`.
- **Account lockout** (migration `0003`: `users.failed_login_count`, `users.locked_until`):
  - `LOGIN_LOCKOUT_THRESHOLD` (10) consecutive failures lock an existing account for `LOGIN_LOCKOUT_MINUTES` (15). The counter is incremented atomically in SQL, so it works across processes.
  - While locked, even the correct password gets **423 `AUTH_ACCOUNT_LOCKED`** with `details.retry_after` (seconds) and `locked_until`.
  - A successful login resets the counter.
  - Unknown emails get the identical 401 after a dummy argon2 verify. They count only toward the IP limits.
- **Audit:** `auth.login_failed` (with `consecutive_failures`, no password), `auth.account_locked`, `auth.login_blocked_locked`.

## Lint
`ruff check app tests scripts` uses `[tool.ruff.lint]` in pyproject: select E, F, W, I, B, UP. It ignores B008 (FastAPI `Depends()` defaults) and UP046/UP047 (explicit `Generic[T]` for pydantic generics), and excludes `alembic/versions` (long DDL).

## Pipeline
Jobs live in `processing_jobs`. The worker claims with `UPDATE ... WHERE id = (SELECT ... FOR UPDATE SKIP LOCKED)`, heartbeats
between stages (and detects cancellation), retries with exponential backoff (`attempts < max_attempts`), and re-queues stale
locks (`WORKER_STALE_LOCK_SECONDS`). Stages run in order preprocess → ocr → classify → extract → embed_index → risk → summarize.
Every ML call goes through `asyncio.to_thread`. Each stage writes only its own tables and records `job_stage_runs`
(progress, `metrics.duration_ms`, model versions). Rules:
- **summarize** failure is non-fatal. A `StageError` (bad input, >200 pages) fails the job without retrying.
- **Final status:** `needs_review` when the classification confidence is below the org `review_threshold` (unless it was set manually), a required field's confidence is below 0.6, or the risk level is `critical`. Otherwise `completed`.
- **embed_index:** takes a per-org advisory lock, removes the old FAISS ids, takes new ids from `faiss_id_seq`, and stores the doc mean vector at `storage/<org>/vectors/<doc>.npy`.
- **risk:** `SqlHistoryLookup` provides real SQL for field_occurrences, vendor_amount_stats, vendor_bank_accounts, numeric_history, and near_duplicates (the doc mean vector searched in the org index, restricted to the same doc_type). The engine runs in a thread and bridges to the loop with `run_coroutine_threadsafe`. Reviewer decisions on findings carry over to re-runs by code.
- **Manual corrections survive re-runs:** a manual classification is kept, and manual fields and entities are kept.
- **Anomaly history:** after `assess_risk`, the risk stage calls the optional helper `ml.risk_features(ctx)` (via getattr; it is outside the Protocol, so its absence or a failure is tolerated). It stores the row (NaN/inf dropped) in `risk_assessments.features`. `numeric_history(doc_type)` returns those feature dicts from the current assessments of other non-deleted documents of the same doc_type in the org, newest first. This is what the per-org IsolationForest trains on.
- **org_settings:** `RiskContext.org_settings` is the organization's merged settings. Extra keys (`today`, `risk_weights`, `allowed_jurisdictions`, ...) can be set with `PATCH /organization {settings:{...}}` and are passed through.
- **API startup** starts `warmup_api_ml()` as a background task. It only pre-loads the embedding encoder (`ml.embed(["warmup"])`) in a thread, so startup and /health stay fast. The ML encoder load is lock-guarded, so a request arriving during warmup waits instead of loading twice. `/health/ready` reports `checks.ml.warm` / `warming` / `warmup_seconds` / `warmup_error`.
- **Provider attribution:** streamed chat answers, `risk.explain` audit entries and `risk_explanation` summaries record the provider that actually answered. It is resolved by `ml.resolve_provider` if present, else `intellidoc_ml.genai.providers.resolve_name(requested)`, else "extractive". Summaries and non-streamed answers use `result.provider`.
- **Worker startup** calls `intellidoc_ml.service.warmup()` when it exists (in a thread, duration logged, non-fatal).
- **Failed documents** can be fully reprocessed with `POST /documents/{id}/reprocess` (default: all stages). The risk stage runs with empty fields/entities.
- **Model registry sync** (`models_registry/service.py::sync_inventory`):
  - Pseudo-versions (`not-installed`, `missing`, `unavailable`, `""`, `n/a`, `not-*`, ...) are never registered, and leftover pseudo rows are pruned.
  - If the active row's version is no longer reported by ML, it is replaced by the version ML reports (the one actually loaded).
  - A manual activation is kept while its version is still reported.
- **Startup** seeds global `risk_rules` from `ml.default_risk_rules()` and syncs `ml_models` from `ml.model_inventory()`.

## Search
Hybrid search combines FAISS dense top-50 (via `MLService.embed`/`index_search`; filters become an allow-id set from SQL)
with the Postgres `ts_rank_cd` keyword top-50 (OR of query terms on `document_chunks.text_tsv`), fused with RRF k=60.
Highlights are `[start,end]` offsets into `snippet`.

## Contract deviations / additions (vs 04-api-contracts.md)
1. **Schema:** `users.email` / `invitations.email` use `citext` when the extension exists. pgserver has no contrib, so they fall back to `text` + `CHECK (email = lower(email))`, and the app lower-cases emails. `pgcrypto` is optional (`gen_random_uuid()` is core).
2. **Schema:** added `risk_findings.category text`, needed for `Finding.category` and the `?category` filter.
3. `POST /users/invitations` also returns `token` and `accept_url`, because there is no email delivery in v1.
4. `Organization` = `{id, name, slug, settings: OrgSettings, created_at, updated_at}`. `User` = `{id, email, full_name, role, is_active, last_login_at, created_at}`. Neither is spelled out in 04.
5. `AuditLog.id` is an integer (bigserial), not a UUID.
6. `FindingWithDoc` = `Finding` + `document_id`, `created_at`, `document: {id, filename, doc_type, risk_level}`. Only findings of the *current* assessment of non-deleted documents are listed.
7. `SearchHit.scores.dense` / `.keyword` are `0.0` when that retriever did not return the chunk (never null).
8. `UploadResult` for rejected files: `document_id: null`, `error` ∈ `UNSUPPORTED_MEDIA_TYPE | PAYLOAD_TOO_LARGE | EMPTY_FILE`. A request with 0 files or more than 20 files gets 422 `VALIDATION_ERROR`. Both `files[]` and `files` field names are accepted. Re-uploading a soft-deleted file restores it.
9. `?access_token=` is accepted on **all GET** endpoints (not only file/image/SSE), never on other methods.
10. Chat `stream` may be sent in the body (`{content, stream}`) or as the query `?stream=true`. The SSE `done` message contains only the citations referenced by `[n]` in the answer (all of them if none are referenced). `index` values are stable.
11. Extra endpoints: `GET /review/exports/{export_id}` (the `download_url` target), `GET /health` + `/health/ready` also at the root, and `GET /documents/{id}/file?download=true` (attachment disposition).
12. Pagination cursors are opaque (base64 offset + sort fingerprint). The shape is `{items, next_cursor, total}` as specified.
13. `PATCH /risk/rules/{id}` on a **global** rule does copy-on-write: it creates or updates the org override and returns it (new `id`).
14. `RiskAssessment.component_scores` always has `rules`, `anomaly`, `text_model`, defaulting to 0.0.
15. `/health/ready` returns `{status: ok|degraded, version, checks:{database, storage, faiss_dir, ml}}`, with 503 only when the DB is down.
16. Job SSE: also emits `: ping` keep-alives every 15 s, and `event: error` if the job disappears.
17. Summary `kind` ∈ `executive | key_points | risk_explanation`. `key_points` uses the same summarize call. `risk_explanation` concatenates `explain_finding` over the top 5 findings.
19. `OrgSettings` accepts and returns extra keys besides the four in 04 (e.g. `today`).
20. `MLModel.task` may also be `ocr` (migration 0002). Inventory items with unknown tasks are logged and skipped.
18. Idempotency-Key and the rate limits (auth/upload, per IP per minute) are in-process. slowapi is not used.

## Known gaps
- The review queue computes reasons per document in Python, which is fine for small queues.
- mypy (non-strict, config in pyproject) is clean; `--strict` is not enforced.
- The dev launcher uses `timeout_keep_alive=30`. `scripts/live_smoke.py` retries transport errors 3x with backoff and polls every 3 s. ruff (pinned config) is clean.
