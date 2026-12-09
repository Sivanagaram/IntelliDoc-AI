import { screen, within } from '@testing-library/react';
import { delay, http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { API, server } from '@/test/server';
import { renderRoute, signInAs } from '@/test/utils';
import { SearchPage } from '../pages/SearchPage';

describe('SearchPage', () => {
  it('shows a busy "Searching…" state, then results with a viewer deep link', async () => {
    signInAs('viewer');
    let body: unknown = null;
    server.use(
      http.post(`${API}/search`, async ({ request }) => {
        body = await request.json();
        await delay(150);
        return HttpResponse.json({
          query: 'late fee',
          took_ms: 42,
          results: [
            {
              chunk_id: 'c1',
              document: { id: 'd1', filename: 'contract.pdf', doc_type: 'contract', risk_level: 'medium' },
              page_number: 2,
              snippet: 'A late fee of 5% applies',
              highlights: [[2, 10]],
              bbox: null,
              score: 0.9,
              scores: { dense: 0.8, keyword: 0.5 },
            },
          ],
        });
      }),
    );
    renderRoute(<SearchPage />, { path: '/search', url: '/search?q=late%20fee&mode=semantic' });
    const region = screen.getByRole('region', { name: 'Results' });
    expect(await within(region).findByRole('status')).toHaveTextContent('Searching…');
    expect(region).toHaveAttribute('aria-busy', 'true');
    expect(screen.queryByRole('list', { name: 'Search results' })).not.toBeInTheDocument();

    const list = await screen.findByRole('list', { name: 'Search results' });
    expect(region).toHaveAttribute('aria-busy', 'false');
    expect(within(list).getByRole('link', { name: 'contract.pdf' })).toHaveAttribute('href', '/documents/d1?page=2&hl=c1');
    expect(within(list).getByText('late fee').tagName).toBe('MARK');
    expect(body).toEqual({ query: 'late fee', mode: 'semantic', k: 20 });
  });
});
