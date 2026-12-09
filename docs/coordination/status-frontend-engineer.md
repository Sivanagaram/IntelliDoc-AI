# Status: frontend-engineer

_Last updated: 2026-12-08_

## Done (code on disk, `tsc` clean, `eslint` clean as of last run)
- Scaffold: Vite 6 + React 18 + TS strict, Tailwind 3, ESLint 9 (feature-isolation rule F-1 enforced via `no-restricted-imports`), Vitest 2 + Testing Library + MSW 2 (tests only).
- Dev server port 5173, proxy `/api` → `http://127.0.0.1:8000`.
- `shared/api`: `types.ts` (hand-written from 04), `client.ts` (Bearer, single in-flight refresh, logout on refresh failure, ApiError from envelope), `sse.ts` (SSEParser, `postStream` fetch+ReadableStream, `openEventStream` EventSource with `?access_token=` + backoff reconnect), `auth-store.ts`.
- App shell: responsive sidebar / drawer, topbar user menu, dark mode, toasts (sonner), error boundary, 404, ProtectedRoute + RoleRoute.
- Design system (`shared/ui`): Button, Input/Textarea/FormField, Select, Dialog/Sheet/ConfirmDialog, Tabs, Badge/RiskBadge/StatusBadge, ConfidenceBar, DataTable (cursor pagination, sort, selection), EmptyState, ErrorState, Skeleton, KpiTile, Spinner, DateRangePicker, AuthImage, PageCanvas (page PNG + SVG bbox overlay + draw mode).
- Features: auth, dashboard, documents (upload + SSE stepper + list/filters/bulk), viewer, review, risk (findings, finding detail, rules editor with validate + dry-run), search, chat (streaming), admin (users/invites, org settings, models, audit log, job queue).

- Tests: API client (refresh dedupe, logout, envelope, multipart), SSE parser/postStream/abort/EventSource reconnect, login, documents list + upload results + SSE stepper, dashboard data + table fallbacks, chat streaming + citations + error, lib helpers, field parsing.
- `docs/modules/frontend.md`, CR-001 (contract clarifications).

## Verification
- `npm run build` (tsc -b + vite build) passes, `npm run lint` passes (0 warnings), `npm test -- --run` passes (8 files / 37 tests).
- Vitest config lives in `frontend/vitest.config.ts` (vitest 2 bundles Vite 5 types that clash with Vite 6 in `vite.config.ts`).

## Known gaps
- No live `/openapi.json` diff yet (backend was not running). From reading backend code in progress: upload accepts `files` and `files[]`, and `FindingWithDoc` / `UserOut` / `InvitationOut` match.
- Viewer shows one page at a time with lazy thumbnails (no continuous virtualised scroll).
- No Storybook-like `/dev/ui` route. Coverage was not measured against the 70% target.

## Blocked
- Nothing. Backend not running yet, so no `/openapi.json` diff done.

## Assumptions about ambiguous contract points
1. **Upload field name**: each file is appended as multipart field `files` (04 writes `files[]`; FastAPI `list[UploadFile]` binds `files`). `tags` is a CSV string field.
2. **`FindingWithDoc`** is undefined in 04: assumed `Finding` + optional `document: {id, filename, doc_type, risk_level?}` and/or `document_id`, optional `created_at`.
3. **No `GET /risk/findings/{id}`**: the finding detail route is `/risk/findings/:id?document=<docId>` and loads `GET /documents/{docId}/risk`.
4. **Viewer highlight**: no chunk-by-id endpoint, so deep links carry `?page=&hl=<chunk_id>&bbox=x0,y0,x1,y1` (bbox from SearchHit/Citation/Evidence).
5. **`User` / `Invitation` / `Organization` shapes** not spelled out: `User {id,email,full_name,role,is_active,created_at,last_login_at?}`, `Invitation {id,email,role,expires_at,accepted_at?,created_at,token?}` (if `token` is returned the UI shows an invite link), `Organization {id,name,slug,settings}`.
6. Dates `from`/`to` are sent as ISO-8601 UTC datetimes (start / end of the local day).
7. `GET /documents/{id}/summary`, `/risk`, `/fields`, `/classification` returning 404 = "not produced yet" (shown as empty state).
8. Summary regenerate sends `{kind: "executive"}`; reprocess sends `{}` (all stages) with an `Idempotency-Key`.
9. Field PATCH values are typed: number/money → number, date → `YYYY-MM-DD`, line_items → JSON array, else string.
10. Entity label list for manually added entities is a UI list (PERSON, ORG, DATE, MONEY, ADDRESS, IBAN, …).
11. Tokens persisted in localStorage (access + refresh); images, downloads and EventSource use `?access_token=` (backend accepts it on GET only).

## E2E bug-fix round (coordinator's browser E2E)
1. **First chat message lost.** Root cause: `AppShell` wrapped `<Outlet>` in `<ErrorBoundary key={location.pathname}>`, so /chat → /chat/:id remounted ChatPage and its unmount effect aborted the stream. React resolves both lazy route elements to the same ChatPage, so the two routes alone did not remount it. Fixes: the ErrorBoundary takes `resetKey` (it clears the error on navigation, no remount), and one route `chat/:sessionId?`. Test: `app/__tests__/ChatFirstMessage.test.tsx (app-level, since it uses the real router)` uses the real app routes and holds the stream mid-answer. It fails with the old code and passes with the fix.
2. **/admin/models crash on nested metrics.** New `features/admin/components/MetricsView.tsx` renders any JSON shape: formatted scalars, nested sub-lists up to 2 levels, a `<details>` JSON view beyond that. `MLModel.metrics` is now `Record<string, unknown>`. Added the `ocr` task, and unknown tasks are still listed. Test: `features/admin/__tests__/ModelsPage.test.tsx`.
3. **Dashboard horizontal scroll on phones.** The fieldset `min-width: min-content` in DateRangePicker and grid items without `min-w-0` caused it. DateRangePicker now wraps/stacks below sm, and PageHeader, Card, the dashboard grids and chart wrappers get `min-w-0`. Measured on the live stack with headless Chrome: overflow 0 px at 360 and 390 px on /, /documents, /search, /chat, /risk, /admin/models, /admin/users.
4. **Sidebar ended at viewport height.** The outer `<aside>` now stretches with the page and the inner nav is `sticky top-0 h-screen` (desktop: aside height = document height).
5. **Search loading state.** A `role=status` "Searching…" message, an `aria-busy` results region, the skeleton is aria-hidden, and results are in `<ol aria-label="Search results">`. Test: `features/search/__tests__/SearchPage.test.tsx`.

## QA fix: /admin/jobs overflow at 768 px
- Root cause: the stage-dot `sr-only` labels are absolutely positioned, and no ancestor inside the table scroller had a position set. They escaped the `overflow-x-auto` box and widened the document by 58 px wherever the table is wider than its container (md with the sidebar).
- Fix: the shared `DataTable` scroll wrapper is now `relative`, and its root gets `min-w-0`. The stage list is `relative`. The Attempts/Created columns are hidden below lg.
- Measured live on headless Chrome, with sample /jobs rows injected via CDP because nothing is uploaded: 0 px overflow at 360/768/1024/1366 on /admin/jobs, /admin/users, /admin/audit, /documents and /risk.
- Test: `shared/ui/data-table.test.tsx`.
