import { useAuthStore } from './auth-store';
import type { ErrorEnvelope, TokenPair } from './types';

export const API_BASE: string = (import.meta.env.VITE_API_BASE as string | undefined) ?? '/api/v1';

/** Error raised for every non-2xx response, built from the contract's error envelope. */
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;
  readonly requestId: string | null;

  constructor(status: number, code: string, message: string, details: Record<string, unknown> = {}, requestId: string | null = null) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
    this.requestId = requestId;
  }
}

export function isApiError(e: unknown): e is ApiError {
  return e instanceof ApiError;
}

function isEnvelope(v: unknown): v is ErrorEnvelope {
  if (typeof v !== 'object' || v === null || !('error' in v)) return false;
  const err = (v as { error: unknown }).error;
  return typeof err === 'object' && err !== null && 'code' in err && 'message' in err;
}

const FALLBACK_CODES: Record<number, string> = {
  400: 'BAD_REQUEST',
  401: 'UNAUTHENTICATED',
  403: 'FORBIDDEN',
  404: 'NOT_FOUND',
  409: 'CONFLICT',
  413: 'PAYLOAD_TOO_LARGE',
  415: 'UNSUPPORTED_MEDIA_TYPE',
  422: 'VALIDATION_ERROR',
  429: 'RATE_LIMITED',
  503: 'LLM_UNAVAILABLE',
};

export async function toApiError(res: Response): Promise<ApiError> {
  let body: unknown = null;
  try {
    const text = await res.text();
    body = text ? JSON.parse(text) : null;
  } catch {
    body = null;
  }
  if (isEnvelope(body)) {
    const e = body.error;
    return new ApiError(res.status, e.code, e.message, e.details ?? {}, e.request_id ?? res.headers.get('x-request-id'));
  }
  // FastAPI default {detail} shape, just in case
  const detail = typeof body === 'object' && body !== null && 'detail' in body ? (body as { detail: unknown }).detail : null;
  const message = typeof detail === 'string' ? detail : res.statusText || `Request failed (${res.status})`;
  return new ApiError(res.status, FALLBACK_CODES[res.status] ?? 'INTERNAL', message, detail && typeof detail === 'object' ? { detail } : {}, res.headers.get('x-request-id'));
}

// ---------- auth failure hook ----------
type AuthFailureHandler = () => void;
let onAuthFailure: AuthFailureHandler | null = null;
export function setAuthFailureHandler(fn: AuthFailureHandler | null) {
  onAuthFailure = fn;
}

function logoutLocally() {
  useAuthStore.getState().clear();
  onAuthFailure?.();
}

// ---------- refresh (single in-flight promise) ----------
let refreshPromise: Promise<string | null> | null = null;

async function doRefresh(): Promise<string | null> {
  const refreshToken = useAuthStore.getState().refreshToken;
  if (!refreshToken) return null;
  try {
    const res = await fetch(`${API_BASE}/auth/refresh`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Accept: 'application/json' },
      body: JSON.stringify({ refresh_token: refreshToken }),
    });
    if (!res.ok) return null;
    const pair = (await res.json()) as TokenPair;
    useAuthStore.getState().setTokens(pair);
    return pair.access_token;
  } catch {
    return null;
  }
}

/**
 * Refresh the access token. Concurrent callers share one request. Resolves to the new
 * access token, or null (and logs out) when the refresh fails.
 */
export function refreshAccessToken(): Promise<string | null> {
  if (!refreshPromise) {
    refreshPromise = doRefresh()
      .then((token) => {
        if (!token) logoutLocally();
        return token;
      })
      .finally(() => {
        refreshPromise = null;
      });
  }
  return refreshPromise;
}

/** Access token that is valid for at least `skewMs` more, refreshing first if needed. */
export async function getFreshAccessToken(skewMs = 30_000): Promise<string | null> {
  const { accessToken, expiresAt, refreshToken } = useAuthStore.getState();
  if (accessToken && (!expiresAt || expiresAt - Date.now() > skewMs)) return accessToken;
  if (!refreshToken) return accessToken;
  return refreshAccessToken();
}

// ---------- query strings ----------
export type QueryValue = string | number | boolean | null | undefined | (string | number)[];
export type QueryParams = Record<string, QueryValue>;

export function buildQuery(params?: QueryParams): string {
  if (!params) return '';
  const sp = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) {
    if (v === undefined || v === null || v === '') continue;
    if (Array.isArray(v)) v.forEach((item) => sp.append(k, String(item)));
    else sp.append(k, String(v));
  }
  const s = sp.toString();
  return s ? `?${s}` : '';
}

/** URL usable in <img src>/<a href>/EventSource: the backend accepts ?access_token=. */
export function tokenUrl(path: string, params?: QueryParams, token = useAuthStore.getState().accessToken): string {
  return `${API_BASE}${path}${buildQuery({ ...params, access_token: token ?? undefined })}`;
}

// ---------- fetch ----------
export interface RequestOptions {
  method?: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  query?: QueryParams;
  /** JSON body (serialised) or FormData (sent as multipart). */
  body?: unknown;
  headers?: Record<string, string>;
  signal?: AbortSignal;
  /** Send the bearer token and handle 401 with refresh (default true). */
  auth?: boolean;
}

/**
 * fetch with the bearer token. On 401 it refreshes once (shared promise) and retries.
 * Returns the raw Response (ok or not) so streaming callers can read the body.
 */
export async function authorizedFetch(path: string, opts: RequestOptions = {}): Promise<Response> {
  const { method = 'GET', query, body, headers = {}, signal, auth = true } = opts;
  const url = `${API_BASE}${path}${buildQuery(query)}`;
  const isForm = typeof FormData !== 'undefined' && body instanceof FormData;

  const send = (token: string | null) => {
    const h: Record<string, string> = { Accept: 'application/json', ...headers };
    if (body !== undefined && !isForm) h['Content-Type'] = 'application/json';
    if (auth && token) h.Authorization = `Bearer ${token}`;
    return fetch(url, {
      method,
      headers: h,
      body: body === undefined ? undefined : isForm ? (body as FormData) : JSON.stringify(body),
      signal,
    });
  };

  const res = await send(auth ? useAuthStore.getState().accessToken : null);
  if (res.status !== 401 || !auth) return res;
  if (!useAuthStore.getState().refreshToken) {
    logoutLocally();
    return res;
  }
  const newToken = await refreshAccessToken();
  if (!newToken) return res;
  return send(newToken);
}

export async function request<T>(path: string, opts: RequestOptions = {}): Promise<T> {
  const res = await authorizedFetch(path, opts);
  if (!res.ok) throw await toApiError(res);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

type Opts = Omit<RequestOptions, 'method' | 'body'>;
export const api = {
  get: <T>(path: string, opts?: Opts) => request<T>(path, { ...opts, method: 'GET' }),
  post: <T>(path: string, body?: unknown, opts?: Opts) => request<T>(path, { ...opts, method: 'POST', body }),
  put: <T>(path: string, body?: unknown, opts?: Opts) => request<T>(path, { ...opts, method: 'PUT', body }),
  patch: <T>(path: string, body?: unknown, opts?: Opts) => request<T>(path, { ...opts, method: 'PATCH', body }),
  delete: <T = void>(path: string, opts?: Opts) => request<T>(path, { ...opts, method: 'DELETE' }),
};

/** Human-readable message for any thrown value. */
export function errorMessage(e: unknown): string {
  if (isApiError(e)) return e.message;
  if (e instanceof Error) return e.message;
  return 'Something went wrong';
}
