import { render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { createMemoryRouter, RouterProvider } from 'react-router-dom';
import { describe, expect, it } from 'vitest';
import { AppProviders } from '@/app/App';
import { routes } from '@/app/router';
import { API, server } from '@/test/server';
import { signInAs, testQueryClient } from '@/test/utils';

const now = '2026-12-08T10:00:00Z';

describe('Chat: first message in a new chat (real app routes)', () => {
  it('keeps streaming across /chat → /chat/:id and keeps the answer visible', async () => {
    signInAs('viewer');
    let created = false;
    let saved: unknown[] = [];
    let streamAborted = false;
    let release: () => void = () => {};
    const gate = new Promise<void>((r) => {
      release = r;
    });
    const done = { id: 'm-2', role: 'assistant', content: 'Hello world from the docs.', citations: [], created_at: now };
    server.use(
      http.get(`${API}/chat/sessions`, () =>
        HttpResponse.json({ items: created ? [{ id: 's-new', title: 'Hi there', document_ids: [], created_at: now, updated_at: now }] : [], next_cursor: null, total: created ? 1 : 0 }),
      ),
      http.post(`${API}/chat/sessions`, () => {
        created = true;
        return HttpResponse.json({ id: 's-new', title: 'Hi there', document_ids: [], created_at: now, updated_at: now }, { status: 201 });
      }),
      http.get(`${API}/chat/sessions/s-new`, () => HttpResponse.json({ id: 's-new', title: 'Hi there', document_ids: [], created_at: now, updated_at: now, messages: saved })),
      http.post(`${API}/chat/sessions/s-new/messages`, ({ request }) => {
        request.signal.addEventListener('abort', () => {
          streamAborted = true;
        });
        const enc = new TextEncoder();
        const chunks = [
          'event: citations\ndata: []\n\n',
          'event: token\ndata: {"delta":"Hello "}\n\n',
          'event: token\ndata: {"delta":"world"}\n\n',
          'event: token\ndata: {"delta":" from the docs."}\n\n',
          `event: done\ndata: ${JSON.stringify(done)}\n\n`,
        ];
        return new HttpResponse(
          new ReadableStream<Uint8Array>({
            async start(c) {
              for (const ch of chunks) {
                await new Promise((r) => setTimeout(r, 60));
                // Hold the rest of the answer until the test has checked the in-flight (partial) answer.
                if (ch.includes('from the docs')) await gate;
                if (ch.startsWith('event: done')) saved = [{ id: 'm-1', role: 'user', content: 'Hi there', citations: [], created_at: now }, done];
                c.enqueue(enc.encode(ch));
              }
              c.close();
            },
          }),
          { headers: { 'Content-Type': 'text/event-stream' } },
        );
      }),
    );

    const router = createMemoryRouter(routes, { initialEntries: ['/chat'], future: { v7_relativeSplatPath: true } });
    render(
      <AppProviders client={testQueryClient()}>
        <RouterProvider router={router} future={{ v7_startTransition: true }} />
      </AppProviders>,
    );

    const box = await screen.findByLabelText('Message', {}, { timeout: 10_000 });
    await userEvent.type(box, 'Hi there{Enter}');

    await waitFor(() => expect(router.state.location.pathname).toBe('/chat/s-new'));
    // Partial streamed tokens render after the navigation: the page did not remount and
    // the in-flight stream was not aborted (nothing is saved server-side yet).
    expect(await screen.findByText('Hello world')).toBeInTheDocument();
    expect(screen.queryByText('Stopped.')).not.toBeInTheDocument();
    release();
    // The final message stays visible once the stream is done and the session refetches.
    await waitFor(() => expect(screen.getByText('Hello world from the docs.')).toBeInTheDocument());
    await waitFor(() => expect(screen.getByRole('button', { name: 'Helpful' })).toBeInTheDocument());
    expect(screen.queryByText('Stopped.')).not.toBeInTheDocument();
    expect(streamAborted).toBe(false);
  });
});
