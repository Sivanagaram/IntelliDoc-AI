import { QueryClient } from '@tanstack/react-query';
import { render } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import type { ReactElement } from 'react';
import { createMemoryRouter, RouterProvider, type RouteObject } from 'react-router-dom';
import { AppProviders } from '@/app/App';
import { useAuthStore } from '@/shared/api/auth-store';
import type { DocumentSummary, Role, UserMe } from '@/shared/api/types';
import { API, server } from './server';

export function testQueryClient() {
  return new QueryClient({ defaultOptions: { queries: { retry: false, gcTime: Infinity }, mutations: { retry: false } } });
}

export function makeUser(role: Role = 'admin'): UserMe {
  return { id: 'u-1', email: 'ada@example.com', full_name: 'Ada Lovelace', role, org: { id: 'o-1', name: 'Acme', slug: 'acme' } };
}

/** Pretend a session exists and serve /auth/me for it. */
export function signInAs(role: Role = 'admin') {
  useAuthStore.getState().setTokens({ access_token: 'access-1', refresh_token: 'refresh-1', token_type: 'bearer', expires_in: 900 });
  server.use(http.get(`${API}/auth/me`, () => HttpResponse.json(makeUser(role))));
}

export function renderRoute(element: ReactElement, { path = '/', url = '/', extra = [] as RouteObject[] } = {}) {
  const client = testQueryClient();
  const router = createMemoryRouter([{ path, element }, ...extra, { path: '*', element: <div>Other route</div> }], { initialEntries: [url], future: { v7_relativeSplatPath: true } });
  const utils = render(
    <AppProviders client={client}>
      <RouterProvider router={router} future={{ v7_startTransition: true }} />
    </AppProviders>,
  );
  return { ...utils, router, client };
}

export function makeDoc(over: Partial<DocumentSummary> = {}): DocumentSummary {
  return {
    id: 'd-1',
    filename: 'invoice-001.pdf',
    mime_type: 'application/pdf',
    page_count: 2,
    status: 'completed',
    doc_type: 'invoice',
    classification_confidence: 0.93,
    risk_score: 72,
    risk_level: 'high',
    open_findings: 2,
    tags: ['q4'],
    uploaded_by: { id: 'u-1', full_name: 'Ada Lovelace' },
    created_at: '2026-12-01T10:00:00Z',
    processed_at: '2026-12-01T10:01:00Z',
    ...over,
  };
}
