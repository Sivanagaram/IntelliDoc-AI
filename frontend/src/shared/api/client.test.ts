import { http, HttpResponse } from 'msw';
import { describe, expect, it, vi } from 'vitest';
import { API, server } from '@/test/server';
import { useAuthStore } from './auth-store';
import { api, ApiError, buildQuery, refreshAccessToken, setAuthFailureHandler, tokenUrl } from './client';

function seedTokens(access = 'old-access', refresh = 'refresh-1') {
  useAuthStore.getState().setTokens({ access_token: access, refresh_token: refresh, token_type: 'bearer', expires_in: 900 });
}

describe('api client', () => {
  it('sends the bearer token and parses JSON', async () => {
    seedTokens('tok-a');
    let auth: string | null = null;
    server.use(
      http.get(`${API}/documents`, ({ request }) => {
        auth = request.headers.get('authorization');
        return HttpResponse.json({ items: [], next_cursor: null, total: 0 });
      }),
    );
    const page = await api.get<{ total: number }>('/documents', { query: { status: 'completed', q: '', tag: undefined } });
    expect(page.total).toBe(0);
    expect(auth).toBe('Bearer tok-a');
  });

  it('maps the error envelope to ApiError', async () => {
    seedTokens();
    server.use(
      http.get(`${API}/documents/missing`, () =>
        HttpResponse.json(
          { error: { code: 'DOCUMENT_NOT_FOUND', message: 'Document not found', details: { id: 'missing' }, request_id: 'req-42' } },
          { status: 404 },
        ),
      ),
    );
    const err = await api.get('/documents/missing').catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    const e = err as ApiError;
    expect(e.status).toBe(404);
    expect(e.code).toBe('DOCUMENT_NOT_FOUND');
    expect(e.message).toBe('Document not found');
    expect(e.details).toEqual({ id: 'missing' });
    expect(e.requestId).toBe('req-42');
  });

  it('falls back to a status-derived code for non-envelope errors', async () => {
    seedTokens();
    server.use(http.get(`${API}/x`, () => new HttpResponse('boom', { status: 500, statusText: 'Server Error' })));
    const e = (await api.get('/x').catch((x: unknown) => x)) as ApiError;
    expect(e.code).toBe('INTERNAL');
    expect(e.status).toBe(500);
  });

  it('refreshes once for concurrent 401s and retries each request with the new token', async () => {
    seedTokens('expired');
    let refreshCalls = 0;
    server.use(
      http.post(`${API}/auth/refresh`, async ({ request }) => {
        refreshCalls += 1;
        const body = (await request.json()) as { refresh_token: string };
        expect(body.refresh_token).toBe('refresh-1');
        await new Promise((r) => setTimeout(r, 20));
        return HttpResponse.json({ access_token: 'fresh', refresh_token: 'refresh-2', token_type: 'bearer', expires_in: 900 });
      }),
      http.get(`${API}/items/:n`, ({ request, params }) => {
        if (request.headers.get('authorization') !== 'Bearer fresh') {
          return HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'expired', details: {}, request_id: 'r' } }, { status: 401 });
        }
        return HttpResponse.json({ n: params.n });
      }),
    );
    const results = await Promise.all([api.get<{ n: string }>('/items/1'), api.get<{ n: string }>('/items/2'), api.get<{ n: string }>('/items/3')]);
    expect(results.map((r) => r.n)).toEqual(['1', '2', '3']);
    expect(refreshCalls).toBe(1);
    expect(useAuthStore.getState().accessToken).toBe('fresh');
    expect(useAuthStore.getState().refreshToken).toBe('refresh-2');
  });

  it('logs out when the refresh fails', async () => {
    seedTokens('expired');
    const onFail = vi.fn();
    setAuthFailureHandler(onFail);
    server.use(
      http.post(`${API}/auth/refresh`, () => HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'bad refresh', details: {}, request_id: 'r' } }, { status: 401 })),
      http.get(`${API}/auth/me`, () => HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'Token expired', details: {}, request_id: 'r' } }, { status: 401 })),
    );
    const e = (await api.get('/auth/me').catch((x: unknown) => x)) as ApiError;
    expect(e.code).toBe('UNAUTHENTICATED');
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(useAuthStore.getState().refreshToken).toBeNull();
    expect(onFail).toHaveBeenCalledTimes(1);
    setAuthFailureHandler(null);
  });

  it('does not refresh for unauthenticated (public) calls', async () => {
    let refreshed = false;
    server.use(
      http.post(`${API}/auth/refresh`, () => {
        refreshed = true;
        return HttpResponse.json({});
      }),
      http.post(`${API}/auth/login`, () => HttpResponse.json({ error: { code: 'UNAUTHENTICATED', message: 'Invalid credentials', details: {}, request_id: 'r' } }, { status: 401 })),
    );
    const e = (await api.post('/auth/login', { email: 'a', password: 'b' }, { auth: false }).catch((x: unknown) => x)) as ApiError;
    expect(e.message).toBe('Invalid credentials');
    expect(refreshed).toBe(false);
  });

  it('sends FormData as multipart without a JSON content type', async () => {
    seedTokens();
    let ctype = '';
    let names: string[] = [];
    server.use(
      http.post(`${API}/documents`, async ({ request }) => {
        ctype = request.headers.get('content-type') ?? '';
        const fd = await request.formData();
        names = fd.getAll('files').map((f) => (f as File).name);
        return HttpResponse.json({ items: [] }, { status: 202 });
      }),
    );
    const fd = new FormData();
    fd.append('files', new File(['a'], 'a.pdf', { type: 'application/pdf' }));
    fd.append('files', new File(['b'], 'b.png', { type: 'image/png' }));
    await api.post('/documents', fd);
    expect(ctype).toMatch(/multipart\/form-data/);
    expect(names).toEqual(['a.pdf', 'b.png']);
  });

  it('returns undefined for 204', async () => {
    seedTokens();
    server.use(http.delete(`${API}/documents/d1`, () => new HttpResponse(null, { status: 204 })));
    await expect(api.delete('/documents/d1')).resolves.toBeUndefined();
  });

  it('refreshAccessToken returns null without a refresh token', async () => {
    await expect(refreshAccessToken()).resolves.toBeNull();
  });
});

describe('url helpers', () => {
  it('buildQuery skips empty values and repeats arrays', () => {
    expect(buildQuery({ a: 1, b: '', c: undefined, d: null, e: ['x', 'y'], f: false })).toBe('?a=1&e=x&e=y&f=false');
    expect(buildQuery({})).toBe('');
  });
  it('tokenUrl appends access_token', () => {
    seedTokens('img-token');
    expect(tokenUrl('/documents/1/pages/2/image', { width: 800 })).toBe(`${API}/documents/1/pages/2/image?width=800&access_token=img-token`);
  });
});
