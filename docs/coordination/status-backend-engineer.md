# Status: backend-engineer

_Last updated: 2026-12-08 (integration fixes round 1)_

## Done
- All of 04 §1–§10 is implemented under `/api/v1` (see `docs/modules/backend.md`).
- Integration review fixes:
  1. Anomaly feature rows are persisted (`risk_assessments.features`, migration `0002`). `numeric_history` returns them.
  2. `model_task` gains `'ocr'`. Inventory sync tolerates unknown tasks and DB errors.
  3. `scripts/dev.py` runs the worker as a separate child process by default (`--embedded-worker` to opt in) and stops it on exit/Ctrl+C.
  4. uvicorn `timeout_keep_alive=30`. `live_smoke.py` retries transport errors and polls every 3 s.
  5. The worker calls `intellidoc_ml.service.warmup()` at startup (non-fatal, timed).
  6. Org settings extras (`today`, ...) pass through to `RiskContext.org_settings`.
  7. A failed document is fully reprocessable. The risk stage tolerates no fields/entities.
- Round 2: API background embedding warmup with `/health/ready` `ml.warm`. Streamed chat, explain and risk_explanation now record the resolved provider instead of the requested one.
- Round 3: model registry reconciliation. A stale active version or pseudo-version such as `not-installed` is replaced by the version ML reports. Pseudo rows are pruned.
- Round 4: robust embedded-Postgres lifecycle in dev.py (reuse a running server, survive crash-recovery start timeouts, clean shutdown, `--keep-db`). Ruff config pinned in pyproject and the codebase is clean under it.
- Round 5: auth brute-force protection. Separate rate-limit buckets (login 5/min/IP plus 5/min/IP+email, register/accept 10, refresh 30). Persistent lockout after 10 failures for 15 min (423 AUTH_ACCOUNT_LOCKED), migration 0003, audit events.
- Round 6: JWT secret startup guard, `.env.example` + `.gitignore`, `.env` exported for the ML package, mypy clean.
- Round 7 (final QA §4):
  - ML-owned redaction: raw text plus `redact=`, and the audit `redacted` flag = setting AND external provider.
  - Model hot-reload on activate, with rollback and 409. Worker ModelSync.
  - Retention purge job plus `scripts/purge.py`.
  - Prometheus `/metrics` (API, guarded) and the worker exporter.
- Tests: 99 passed (pytest, real Postgres via pgserver, FakeMLService). ruff clean.

## Blocked / notes
- The real-ML live run is done by the coordinator. `ml` was not reinstalled into `backend/.venv`, as requested.

## Contract deviations
See the numbered list in `docs/modules/backend.md`. New in this round:
- #19: `OrgSettings` passes extra keys through.
- #20: `MLModel.task` may be `ocr`.
