# Frontend module (`frontend/`)

React 18 + TypeScript (strict) + Vite 6 SPA for IntelliDoc AI. It talks only to the real API (`/api/v1`) and has no mock mode. MSW is used **only** inside Vitest tests.

## Run

```bash
cd frontend
npm install
npm run dev            # http://localhost:5173; /api is proxied to http://127.0.0.1:8000
npm run build          # tsc -b && vite build → dist/
npm run lint           # eslint, zero warnings allowed
npm test -- --run      # vitest + Testing Library + MSW
npm run typecheck
```

`VITE_API_BASE` overrides the API base (default `/api/v1`, through the dev proxy). Tests set it to `http://localhost/api/v1`.

## Structure

```
src/
├── main.tsx, index.css
├── app/                 App.tsx (QueryClient, Toaster, auth-failure hook), router.tsx (lazy routes),
│   │                    nav.config.ts
│   └── layout/          AppShell (sidebar / mobile drawer, topbar, theme, user menu), ProtectedRoute,
│                        RoleRoute, PublicOnlyRoute, ErrorBoundary, NotFound
├── shared/
│   ├── api/             types.ts (hand-written mirror of 04), client.ts, sse.ts, auth-store.ts
│   ├── ui/              design system (Button, Input, Select, Dialog, Sheet, Tabs, Badge, RiskBadge,
│   │                    StatusBadge, ConfidenceBar, DataTable, EmptyState, ErrorState, Skeleton, KpiTile,
│   │                    Spinner, DateRangePicker, AuthImage, PageCanvas/PageThumb, RequireRole, toast)
│   ├── hooks/           useAuth, useTheme, useDebounce, useCursorPagination, useDateRange, useHotkeys,
│   │                    useElementWidth
│   └── lib/             cn, format, bbox, roles, links (route URL builders / viewer deep links)
├── features/<name>/     index.ts (route components only) · api.ts (TanStack Query hooks) · pages/ ·
│                        components/ · store.ts (Zustand UI state, optional) · __tests__/
│   auth · dashboard · documents · viewer · review · risk · search · chat · admin
└── test/                setup.ts, MSW server, FakeEventSource, render helpers, jsdom-env.ts
```

**Rule F-1 is lint-enforced.** A feature imports only `@/shared/*`. It reaches other features only through route URLs (`shared/lib/links.ts`).

## Routes

| Path | Feature | Min role |
|---|---|---|
| `/login`, `/register`, `/invite?token=` | auth | public |
| `/` | dashboard (pipeline health shown to admins only) | viewer |
| `/documents` | documents: upload (analyst), list, filters, bulk actions (analyst) | viewer |
| `/documents/:id?page=&hl=&bbox=` | viewer | viewer |
| `/review`, `/review/:id` | review | reviewer |
| `/risk`, `/risk/findings/:id?document=` | risk findings | viewer |
| `/risk/rules` | rules (editing is admin only) | analyst |
| `/search?q=&mode=&types=&risk=&from=&to=` | search | viewer |
| `/chat`, `/chat/:sessionId` | chat | viewer |
| `/admin/users`, `/admin/settings`, `/admin/models`, `/admin/audit`, `/admin/jobs` | admin | admin |

## API client

- `client.ts` sends `Authorization: Bearer`. On a 401 it calls `POST /auth/refresh` through **one shared in-flight promise**, then retries once. If the refresh fails, it clears the session and triggers the auth-failure handler, and `ProtectedRoute` redirects to `/login`. Non-2xx responses become `ApiError {status, code, message, details, requestId}` from the error envelope.
- `sse.ts` has three parts:
  - `SSEParser`: incremental and chunk-safe.
  - `postStream`: fetch + ReadableStream with AbortController. Chat uses it for the `citations` / `token` / `done` / `error` events.
  - `openEventStream`: EventSource with `?access_token=` and exponential-backoff reconnect using a refreshed token. Jobs use it for the `stage` / `status` / `done` events.
- Page images, thumbnails and the original-file download use `?access_token=` URLs (`tokenUrl`, `AuthImage`). `AuthImage` refreshes the token once if an image fails to load.

## Viewer overlay

`PageCanvas` places an `<svg viewBox="0 0 1 1" preserveAspectRatio="none">` over the page PNG. Normalised bboxes map straight onto it at every zoom level. The overlay layers are OCR lines, entities (PII drawn in a separate colour), fields, risk evidence, and the selection / deep-link highlight. In draw mode, a drag produces a normalised bbox; review uses this to add entities.

## Testing

Vitest runs in a custom environment, `src/test/jsdom-env.ts`. It is jsdom, but it keeps Node's `fetch`, `AbortController`, `FormData` and `Blob`, so MSW interception and aborts behave as they do in a browser. The tests cover:
- the API client (refresh de-duplication, logout on refresh failure, error envelope, multipart);
- the SSE parser, `postStream` (including abort) and `openEventStream` (reconnect);
- login;
- the documents list and filters, upload results (queued / duplicate / rejected), and the live SSE stepper;
- the dashboard rendering API data, including the table fallbacks;
- chat streaming with citation chips, the error event and feedback;
- the lib helpers and field-value parsing.

## Contract assumptions

See `docs/coordination/status-frontend-engineer.md` and `docs/change-requests/CR-001-frontend-engineer-contract-clarifications.md`.
