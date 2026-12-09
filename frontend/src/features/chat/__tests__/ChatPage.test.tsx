import { screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { API, server } from '@/test/server';
import { renderRoute, signInAs } from '@/test/utils';
import { ChatPage } from '../pages/ChatPage';

const session = { id: 's-1', title: 'Payments', document_ids: [], created_at: '2026-12-01T00:00:00Z', updated_at: '2026-12-01T00:00:00Z' };
const citation = { index: 1, chunk_id: 'ch-9', document_id: 'd-7', filename: 'invoice-7.pdf', page_number: 3, snippet: 'Payment due in 30 days', bbox: [0.1, 0.2, 0.5, 0.25], score: 0.81 };

function stream(chunks: string[], delayMs = 10) {
  const enc = new TextEncoder();
  return new HttpResponse(
    new ReadableStream<Uint8Array>({
      async start(c) {
        for (const ch of chunks) {
          await new Promise((r) => setTimeout(r, delayMs));
          c.enqueue(enc.encode(ch));
        }
        c.close();
      },
    }),
    { headers: { 'Content-Type': 'text/event-stream' } },
  );
}

describe('ChatPage', () => {
  it('streams an answer with citation chips that deep-link to the viewer', async () => {
    signInAs('viewer');
    let posted: unknown = null;
    let messages: unknown[] = [];
    server.use(
      http.get(`${API}/chat/sessions`, () => HttpResponse.json({ items: [session], next_cursor: null, total: 1 })),
      http.get(`${API}/chat/sessions/s-1`, () => HttpResponse.json({ ...session, messages })),
      http.post(`${API}/chat/sessions/s-1/messages`, async ({ request }) => {
        posted = await request.json();
        const done = { id: 'm-2', role: 'assistant', content: 'Payment is due in 30 days [1].', citations: [citation], created_at: '2026-12-01T00:00:05Z' };
        messages = [{ id: 'm-1', role: 'user', content: 'When is payment due?', citations: [], created_at: '2026-12-01T00:00:04Z' }, done];
        return stream([
          `event: citations\ndata: ${JSON.stringify([citation])}\n\n`,
          'event: token\ndata: {"delta":"Payment is due "}\n\n',
          'event: token\ndata: {"delta":"in 30 days [1]."}\n\n',
          `event: done\ndata: ${JSON.stringify(done)}\n\n`,
        ]);
      }),
      http.post(`${API}/chat/messages/m-2/feedback`, () => new HttpResponse(null, { status: 204 })),
    );

    renderRoute(<ChatPage />, { path: '/chat/:sessionId', url: '/chat/s-1' });
    expect((await screen.findAllByText('Payments')).length).toBeGreaterThan(0);
    await userEvent.type(screen.getByLabelText('Message'), 'When is payment due?{Enter}');

    const chip = await screen.findByRole('link', { name: /Source 1: invoice-7.pdf, page 3/ });
    expect(chip).toHaveAttribute('href', '/documents/d-7?page=3&hl=ch-9&bbox=0.1000%2C0.2000%2C0.5000%2C0.2500');
    expect(posted).toEqual({ content: 'When is payment due?', stream: true });
    expect(await screen.findByText(/Payment is due in 30 days/)).toBeInTheDocument();

    const helpful = await screen.findByRole('button', { name: 'Helpful' });
    await userEvent.click(helpful);
    await waitFor(() => expect(helpful).toHaveAttribute('aria-pressed', 'true'));
  });

  it('shows a stream error event with a retry action', async () => {
    signInAs('viewer');
    server.use(
      http.get(`${API}/chat/sessions`, () => HttpResponse.json({ items: [session], next_cursor: null, total: 1 })),
      http.get(`${API}/chat/sessions/s-1`, () => HttpResponse.json({ ...session, messages: [] })),
      http.post(`${API}/chat/sessions/s-1/messages`, () => stream(['event: error\ndata: {"code":"LLM_UNAVAILABLE","message":"Provider unavailable"}\n\n'])),
    );
    renderRoute(<ChatPage />, { path: '/chat/:sessionId', url: '/chat/s-1' });
    await screen.findAllByText('Payments');
    await userEvent.type(screen.getByLabelText('Message'), 'hello{Enter}');
    expect(await screen.findByText('Provider unavailable')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Retry' })).toBeInTheDocument();
  });
});
