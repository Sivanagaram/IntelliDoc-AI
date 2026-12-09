import { http, HttpResponse } from 'msw';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { FakeEventSource } from '@/test/fake-event-source';
import { API, server } from '@/test/server';
import { useAuthStore } from './auth-store';
import { ApiError } from './client';
import { openEventStream, postStream, SSEParser } from './sse';

function sseResponse(chunks: string[], delayMs = 0) {
  const enc = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    async start(controller) {
      for (const c of chunks) {
        if (delayMs) await new Promise((r) => setTimeout(r, delayMs));
        controller.enqueue(enc.encode(c));
      }
      controller.close();
    },
  });
  return new HttpResponse(stream, { headers: { 'Content-Type': 'text/event-stream' } });
}

describe('SSEParser', () => {
  it('parses events split across arbitrary chunk boundaries', () => {
    const p = new SSEParser();
    const raw = 'event: citations\ndata: [{"index":1}]\n\nevent: token\ndata: {"delta":"Hel"}\n\nevent: token\ndata: {"delta":"lo"}\n\n';
    const out = [];
    for (let i = 0; i < raw.length; i += 7) out.push(...p.feed(raw.slice(i, i + 7)));
    out.push(...p.end());
    expect(out).toEqual([
      { event: 'citations', data: '[{"index":1}]' },
      { event: 'token', data: '{"delta":"Hel"}' },
      { event: 'token', data: '{"delta":"lo"}' },
    ]);
  });

  it('handles CRLF, comments, ids, multi-line data and default event name', () => {
    const p = new SSEParser();
    const out = p.feed(': keep-alive\r\nid: 7\r\ndata: line1\r\ndata: line2\r\n\r\ndata:nospace\n\n');
    expect(out).toEqual([
      { event: 'message', data: 'line1\nline2', id: '7' },
      { event: 'message', data: 'nospace', id: '7' },
    ]);
  });

  it('flushes a trailing event without a blank line on end()', () => {
    const p = new SSEParser();
    expect(p.feed('event: done\ndata: {"id":"m1"}')).toEqual([]);
    expect(p.end()).toEqual([{ event: 'done', data: '{"id":"m1"}' }]);
  });
});

describe('postStream', () => {
  it('dispatches typed events from a fetch stream', async () => {
    useAuthStore.getState().setTokens({ access_token: 't', refresh_token: 'r', token_type: 'bearer', expires_in: 900 });
    let accept = '';
    server.use(
      http.post(`${API}/chat/sessions/s1/messages`, ({ request }) => {
        accept = request.headers.get('accept') ?? '';
        return sseResponse(['event: citations\ndata: []\n\n', 'event: token\ndata: {"delta":"Hi"}\n', '\nevent: done\ndata: {"id":"m1"}\n\n'], 5);
      }),
    );
    const tokens: string[] = [];
    const done = vi.fn();
    const cites = vi.fn();
    await postStream<{ citations: unknown[]; token: { delta: string }; done: { id: string } }>('/chat/sessions/s1/messages', {
      body: { content: 'q', stream: true },
      handlers: { citations: cites, token: (t) => tokens.push(t.delta), done },
    });
    expect(accept).toBe('text/event-stream');
    expect(cites).toHaveBeenCalledWith([]);
    expect(tokens).toEqual(['Hi']);
    expect(done).toHaveBeenCalledWith({ id: 'm1' });
  });

  it('rejects with ApiError on an error envelope', async () => {
    server.use(
      http.post(`${API}/chat/sessions/s1/messages`, () =>
        HttpResponse.json({ error: { code: 'LLM_UNAVAILABLE', message: 'No provider', details: {}, request_id: 'r' } }, { status: 503 }),
      ),
    );
    const err = await postStream('/chat/sessions/s1/messages', { body: {}, handlers: {} }).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).code).toBe('LLM_UNAVAILABLE');
  });

  it('can be aborted', async () => {
    server.use(http.post(`${API}/chat/sessions/s1/messages`, () => sseResponse(['event: token\ndata: {"delta":"a"}\n\n', 'event: token\ndata: {"delta":"b"}\n\n'], 200)));
    const ctrl = new AbortController();
    const p = postStream('/chat/sessions/s1/messages', { body: {}, signal: ctrl.signal, handlers: {} });
    setTimeout(() => ctrl.abort(), 30);
    await expect(p).rejects.toThrow();
    expect(ctrl.signal.aborted).toBe(true);
  });
});

describe('openEventStream', () => {
  afterEach(() => vi.useRealTimers());

  it('connects with ?access_token=, dispatches events and closes on a terminal event', async () => {
    useAuthStore.getState().setTokens({ access_token: 'es-token', refresh_token: 'r', token_type: 'bearer', expires_in: 900 });
    const stage = vi.fn();
    const done = vi.fn();
    openEventStream<{ stage: { stage: string }; done: { job_id: string } }>('/jobs/j1/events', { handlers: { stage, done }, terminalEvents: ['done'] });
    await vi.waitFor(() => expect(FakeEventSource.last()).toBeDefined());
    const es = FakeEventSource.last()!;
    expect(es.url).toBe(`${API}/jobs/j1/events?access_token=es-token`);
    es.emit('stage', { stage: 'ocr' });
    es.emit('done', { job_id: 'j1' });
    expect(stage).toHaveBeenCalledWith({ stage: 'ocr' });
    expect(done).toHaveBeenCalledWith({ job_id: 'j1' });
    expect(es.closed).toBe(true);
  });

  it('reconnects with backoff after an error, then gives up', async () => {
    vi.useFakeTimers();
    useAuthStore.getState().setTokens({ access_token: 'x', refresh_token: 'r', token_type: 'bearer', expires_in: 900 });
    const onError = vi.fn();
    const close = openEventStream('/jobs/j1/events', { handlers: { stage: () => {} }, onError, maxRetries: 1 });
    await vi.waitFor(() => expect(FakeEventSource.instances).toHaveLength(1));
    FakeEventSource.last()!.fail();
    expect(onError).toHaveBeenLastCalledWith(true);
    await vi.advanceTimersByTimeAsync(1100);
    expect(FakeEventSource.instances).toHaveLength(2);
    FakeEventSource.last()!.fail();
    expect(onError).toHaveBeenLastCalledWith(false);
    await vi.advanceTimersByTimeAsync(5000);
    expect(FakeEventSource.instances).toHaveLength(2);
    close();
  });
});
