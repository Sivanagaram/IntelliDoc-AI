# IntelliDoc AI: final integration & QA report

**Date:** 2026-12-09 · **Environment:** Windows 11, CPU only (12 cores), Python 3.12 (uv), Node 24, embedded PostgreSQL 16.2, no LLM API key.
Every result below comes from real runs against the real stack: the real Postgres, the real trained models, and real Chrome driving the real UI.

## 1. Test results

| Suite | What it covers | Result |
|---|---|---|
| ML unit/integration (`ml/`, pytest) | preprocessing, PaddleOCR, classifier v1 + v2, spaCy NER + fields, FAISS (incl. IVF migration), risk rules / IsolationForest / PyTorch clause model, GenAI + redaction, hot-reload | **109 passed** · ruff clean · mypy clean (55 files) |
| Backend (`backend/`, pytest, real Postgres, fake ML) | auth, RBAC matrix, tenancy, upload, queue concurrency, 7-stage pipeline, search, chat SSE, dashboard SQL, registry + hot-reload, brute-force, security config, retention purge, metrics, dev launcher | **99 passed** · ruff clean · mypy clean (96 files) |
| Frontend (`frontend/`) | `tsc -b` (also verified with TypeScript 6.0.3), ESLint (0 warnings), Vitest + MSW, production build | **43 passed** · tsc / lint / build clean |
| Final-round live features | activate classifier v2 → API + worker hot-reload → doc classified by v2.0.0 → rollback to v1; one-document extractive answer vs comparative; redaction audit flags; no PII placeholders; `/metrics` + worker exporter :9101; purge dry-run | **12/12** |
| Browser E2E (real Chrome → UI → API → real ML) | register, upload 11 samples, live processing, viewer + overlays, risk tab, findings, dashboard vs API, semantic search, streamed RAG chat with citations, model registry, phone layout, console/API errors | **20/20** |
| Deep QA vs ground truth (`ml/samples/README.md`) | OCR, ML predictions, extraction, risk rules, anomaly detection, RAG answers, auth security, DB guarantees | **57/57** (pipeline 1, ml 7, ocr 6, risk 11, anomaly 4, rag 7, auth 11, db 10) |
| Live API flows | dedup, field correction, PII, findings dismiss/explain, rule validate/dry-run, reclassify → reprocess, OCR/page image, RBAC 403s, tenant isolation, audit, error envelope | **26/26** |
| UI QA flows | SSE progress stepper, review edit/complete, confirm finding, invite user, dark mode, logout/login, protected routes, mobile drawer, 12 pages × 360/768/1366 px | **18/18** |

### 1.1 UI QA
- Earlier runs scored 15/18. The 3 failures were bugs **in the QA script itself**: the invite link is inside an input, the logged-out redirect is client-side, and the drawer selector and timing were wrong. A targeted re-check confirmed the features worked. After correcting the script, the final run is **18/18**.
- Responsive: **0 px horizontal overflow** on all 12 pages at 360, 768 and 1366 px.

### 1.2 Highlights from the ground-truth checks
- **OCR:** the noisy rotated scanned JPG goes through PaddleOCR (conf 0.994, 43 lines), and the total 1,365.32 is extracted correctly. Native PDFs skip OCR.
- **Classification:** 11/11 correct, with calibrated probabilities that sum to 1.
- **Extraction:** invoice subtotal/tax/total are exact; bank opening/closing balances are exact; the IBAN is normalised; PII (email/phone/person) is flagged.
- **Risk:** all 11 documents get the expected level and findings. For example, `INV_TOTAL_MISMATCH` + `INV_ROUND_AMOUNT` on 02, `INV_DUP_NUMBER` + `INV_BANK_CHANGED` on 03, `ID_EXPIRED` on 11, and `CTR_MISSING_TERMINATION` correctly *not* firing on 04.
- **Anomaly detection:** the mismatched invoice scores 82.7 against 5.1 for the clean one, with a feature-level z-score explanation. Feature rows are persisted for the per-org model.
- **RAG:** scoped and org-wide answers cite the right documents; streaming order is citations → tokens → done; every `[n]` marker maps to a citation.
- **Auth:** token rotation, refresh-reuse detection that revokes the token family, a 5/min login limit, lockout, and role 403s.
- **DB:** the audit log is append-only (UPDATE/DELETE are rejected by a trigger), SHA-256 dedup is enforced, there is one current assessment per document, and FTS vectors are maintained.

## 2. Completed features
- **Ingestion:** PDF (native + scanned), PNG/JPG/TIFF, DOCX; magic-byte validation; 50 MB / 20-file limits; per-org SHA-256 dedup; soft delete.
- **Pipeline:** Postgres SKIP-LOCKED job queue with retries/backoff/stale-lock recovery; 7 stages (preprocess → OCR → classify → extract → embed/index → risk → summarize); live SSE progress; partial reprocess.
- **ML:** PaddleOCR PP-OCRv5; TF-IDF + calibrated LogisticRegression classifier (9 types); spaCy + domain patterns (IBAN mod-97, Luhn, SSN, VAT, …); per-type field extractors with line items; MiniLM embeddings + per-org FAISS; rule DSL (15 default rules); IsolationForest anomaly model; PyTorch multi-label clause-risk model; score fusion with severity floors.
- **GenAI:** Gemini and OpenAI adapters (streaming, retries, fallback), PII redaction for external providers, map-reduce summaries, grounded RAG chat with citations, finding explanations, and a labelled local extractive fallback.
- **Backend API:** 67+ endpoints per the contract; JWT + rotating refresh tokens; RBAC (admin > analyst > reviewer > viewer); invitations; audit log; review/corrections + training export; hybrid search (FAISS + Postgres FTS, RRF); model registry; dashboard from SQL aggregates; health/readiness with ML warmup state.
- **Frontend:** responsive app shell with mobile drawer and dark mode; dashboard; documents (batch upload, live stepper, filters); viewer with bbox overlays; review workspace; risk findings and rules editor; search; streaming chat with citation deep links; admin (users/invites, org settings, models, audit, job queue).
- **Ops:** `scripts/setup.ps1`, `scripts/run_dev.ps1`, a `dev.py` launcher (embedded Postgres reuse / crash-recovery wait / clean shutdown), `.env.example`, a startup guard against the default JWT secret, and pinned lint/type configs.

## 3. Integration errors found and fixed (with owner)
| # | Issue | Owner |
|---|---|---|
| 1 | Default rule `PII_EXPOSURE` rejected by its own validator, so rule seeding crashed | ml |
| 2 | spaCy model not installed with `ml[all]`, so every document failed at extract | ml |
| 3 | Model-inventory task names didn't match the DB enum, so the registry was empty | ml + backend (migration 0002) |
| 4 | Anomaly history returned raw fields instead of feature rows, so the org-level model never activated | backend |
| 5 | Embedded worker froze the API; keep-alive race dropped requests | backend |
| 6 | First search took ~26 s (no API warmup) | backend |
| 7 | Streamed chat recorded `provider=gemini` when the answer was extractive | backend |
| 8 | Registry kept a stale "not-installed" version active | backend |
| 9 | `dev.py` crashed when Postgres needed crash recovery; Postgres not stopped on exit | backend |
| 10 | Login brute-force protection below spec (30/min shared, no lockout) → 5/min + 10-failure lockout | backend (migration 0003) |
| 11 | Default JWT secret accepted in production; `.env` keys never reached the ML package | backend |
| 12 | 10 mypy errors (incl. str vs DocType enum, a `schema` kwarg mismatch); lint rules not pinned | backend |
| 13 | First chat message's stream aborted by an ErrorBoundary remount, so the answer was never shown | frontend |
| 14 | Model registry page crashed on nested metrics | frontend |
| 15 | Horizontal scroll at 390 px (dashboard) and 768 px (`/admin/jobs`); sidebar height; search loading state | frontend |
| 16 | Summaries displayed PII placeholder tokens (`[EMAIL_1]`) | ml |
| 17 | `tsconfig.app.json`: `baseUrl` deprecated in TypeScript 6 (editor error) → removed; `paths` now `./src/*` | coordinator (on request) |
| 18 | PII redaction split across two layers → ML owns it; backend passes raw text + `redact=<org redact_pii>` (contract v1.1) | ml + backend |
| 19 | Extractive answers mixed documents on vague questions → picks the best-matching document (comparative questions still cite several) | ml |
| 20 | No model hot-reload → `reload_model()`; activating a version reloads the API and the worker (verified live with v2) | ml + backend |
| 21 | No retention hard-delete → worker purge job + `scripts/purge.py` (storage, FAISS ids, rows, audit) | backend |
| 22 | No `/metrics` → Prometheus endpoint (loopback / token) + worker exporter on :9101 | backend |
| 23 | Classifier v2 (PyTorch MLP on embeddings) built: macro-F1 1.0, ECE 0.0004. v1 stays registry-active; switch in Admin → Models | ml |
| 24 | FAISS IVF auto-migration above 200k vectors (recall@10 0.99 in test) | ml |

## 4. Remaining issues & limitations
| Severity | Item |
|---|---|
| Medium | **Models are trained on synthetic data only.** Held-out scores (both classifiers macro-F1 1.0, anomaly AUC ≈ 0.93, clause macro-F1 0.977) overstate real-world accuracy. Retrain on real labelled documents via the review → export → `ml/training/*` loop. Code can't fix this; it needs your data. |
| Medium | **No LLM key configured**, so summaries and chat use the extractive fallback. The Gemini and OpenAI adapters are unit-tested but were never called live. Add `GEMINI_API_KEY` or `OPENAI_API_KEY` in `backend/.env`. |
| Low | On Windows, *hard-killing* the backend (closing the window or killing the process tree) can crash the embedded Postgres. The next start recovers automatically (verified, ~33 s). Ctrl+C shuts down cleanly. |
| Low | The first ML call after start-up loads models (embedding warmup 15–80 s depending on machine load). The API stays responsive; `/health/ready` shows `ml.warm`. |
| Low | Classifier v2 scores slightly lower than v1 on the heavy-noise set (0.9938 vs 1.0), so v1 stays the active default. |
| Not built (by decision) | PP-Structure table model (the geometric parser already extracts every sample table; it would add model downloads and CPU time). SSO is out of scope for v1 per the requirements. |

## 5. How to run
See the top of [README.md](../../README.md):
```powershell
pwsh -File scripts/setup.ps1     # one time
pwsh -File scripts/run_dev.ps1   # starts backend + frontend, opens http://localhost:5173
```
