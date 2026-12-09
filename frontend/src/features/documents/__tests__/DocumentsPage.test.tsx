import { fireEvent, screen, waitFor, within } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { FakeEventSource } from '@/test/fake-event-source';
import { API, server } from '@/test/server';
import { makeDoc, renderRoute, signInAs } from '@/test/utils';
import { useUploadStore } from '../store';
import { DocumentsPage } from '../pages/DocumentsPage';

describe('DocumentsPage', () => {
  it('lists documents from the API and sends filters as query params', async () => {
    signInAs('analyst');
    const seen: URLSearchParams[] = [];
    server.use(
      http.get(`${API}/documents`, ({ request }) => {
        const sp = new URL(request.url).searchParams;
        seen.push(sp);
        const items = sp.get('status') === 'failed' ? [makeDoc({ id: 'd-9', filename: 'broken.pdf', status: 'failed', risk_level: null, risk_score: null })] : [makeDoc(), makeDoc({ id: 'd-2', filename: 'contract.docx', doc_type: 'contract', risk_level: 'low', risk_score: 12 })];
        return HttpResponse.json({ items, next_cursor: 'c2', total: 42 });
      }),
    );
    renderRoute(<DocumentsPage />, { path: '/documents', url: '/documents' });
    expect(await screen.findByText('invoice-001.pdf')).toBeInTheDocument();
    expect(screen.getByText('contract.docx')).toBeInTheDocument();
    expect(screen.getByText(/42 total/)).toBeInTheDocument();
    expect(seen[0]?.get('sort')).toBe('created_at:desc');
    expect(seen[0]?.get('limit')).toBe('25');

    await userEvent.selectOptions(screen.getByLabelText('Status'), 'failed');
    expect(await screen.findByText('broken.pdf')).toBeInTheDocument();
    expect(seen.at(-1)?.get('status')).toBe('failed');

    await userEvent.click(screen.getByRole('button', { name: /Next/ }));
    await waitFor(() => expect(seen.at(-1)?.get('cursor')).toBe('c2'));
  });

  it('shows an empty state', async () => {
    signInAs('viewer');
    server.use(http.get(`${API}/documents`, () => HttpResponse.json({ items: [], next_cursor: null, total: 0 })));
    renderRoute(<DocumentsPage />, { path: '/documents', url: '/documents' });
    expect(await screen.findByText('No documents yet')).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /^Upload$/ })).not.toBeInTheDocument();
  });

  it('uploads a batch and shows per-file results and live job progress', async () => {
    signInAs('analyst');
    useUploadStore.getState().clear();
    let fileNames: string[] = [];
    let tags: FormDataEntryValue | null = null;
    server.use(
      http.get(`${API}/documents`, () => HttpResponse.json({ items: [], next_cursor: null, total: 0 })),
      http.post(`${API}/documents`, async ({ request }) => {
        const fd = await request.formData();
        fileNames = fd.getAll('files').map((f) => (f as File).name);
        tags = fd.get('tags');
        return HttpResponse.json(
          {
            items: [
              { document_id: 'n-1', filename: 'a.pdf', status: 'queued', job_id: 'j-1' },
              { document_id: 'n-2', filename: 'b.pdf', status: 'duplicate', duplicate_of: 'd-1' },
              { document_id: 'n-3', filename: 'c.pdf', status: 'rejected', error: 'Too many pages' },
            ],
          },
          { status: 202 },
        );
      }),
      http.get(`${API}/jobs/j-1`, () =>
        HttpResponse.json({ id: 'j-1', document_id: 'n-1', status: 'running', stages: [], attempts: 1, error: null, created_at: '2026-12-01T00:00:00Z', finished_at: null }),
      ),
    );
    renderRoute(<DocumentsPage />, { path: '/documents', url: '/documents' });
    await userEvent.click(await screen.findByRole('button', { name: 'Upload' }));
    await userEvent.type(screen.getByLabelText(/Tags/), 'q4');
    const input = screen.getByTestId('upload-input');
    const files = ['a.pdf', 'b.pdf', 'c.pdf'].map((n) => new File(['%PDF'], n, { type: 'application/pdf' }));
    fireEvent.change(input, { target: { files } });

    const rows = await screen.findAllByTestId('upload-row');
    expect(rows).toHaveLength(3);
    expect(fileNames).toEqual(['a.pdf', 'b.pdf', 'c.pdf']);
    expect(tags).toBe('q4');
    expect(within(rows[0]!).getByText('Queued')).toBeInTheDocument();
    expect(within(rows[1]!).getByText('Duplicate')).toBeInTheDocument();
    expect(within(rows[1]!).getByRole('link', { name: 'the existing document' })).toHaveAttribute('href', '/documents/d-1');
    expect(within(rows[2]!).getByText('Rejected')).toBeInTheDocument();
    expect(within(rows[2]!).getByText('Too many pages')).toBeInTheDocument();

    // Live SSE progress for the queued job
    await waitFor(() => expect(FakeEventSource.last()?.url).toContain('/jobs/j-1/events?access_token='));
    const es = FakeEventSource.last()!;
    es.emit('stage', { stage: 'ocr', status: 'running', progress_pct: 40, message: 'page 1/2', started_at: null, finished_at: null, metrics: {} });
    expect(await within(rows[0]!).findByText(/OCR: page 1\/2 \(40%\)/)).toBeInTheDocument();
    es.emit('stage', { stage: 'ocr', status: 'succeeded', progress_pct: 100, message: null, started_at: null, finished_at: null, metrics: {} });
    es.emit('done', { job_id: 'j-1', document_status: 'completed' });
    expect(await within(rows[0]!).findByText('Processing finished.')).toBeInTheDocument();
    expect(es.closed).toBe(true);
  });
});
