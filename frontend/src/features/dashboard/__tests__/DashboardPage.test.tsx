import { screen, within } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { API, server } from '@/test/server';
import { renderRoute, signInAs } from '@/test/utils';
import { DashboardPage } from '../pages/DashboardPage';

function handlers(seen: { overview?: URLSearchParams; health: number }) {
  return [
    http.get(`${API}/dashboard/overview`, ({ request }) => {
      seen.overview = new URL(request.url).searchParams;
      return HttpResponse.json({
        documents_total: 1234,
        processed_today: 17,
        needs_review: 5,
        failed: 2,
        avg_risk_score: 41.26,
        by_type: { invoice: 900, contract: 334 },
        by_risk: { low: 700, medium: 300, high: 200, critical: 34 },
      });
    }),
    http.get(`${API}/dashboard/risk-trend`, () =>
      HttpResponse.json({ buckets: [{ t: '2026-12-01T00:00:00Z', low: 3, medium: 2, high: 1, critical: 0 }] }),
    ),
    http.get(`${API}/dashboard/top-findings`, () =>
      HttpResponse.json({ items: [{ code: 'DUP_INVOICE', title: 'Duplicate invoice number', count: 12, severity: 'high' }] }),
    ),
    http.get(`${API}/dashboard/pipeline-health`, () => {
      seen.health += 1;
      return HttpResponse.json({ queue_depth: 8, failed_24h: 1, stage_latency: [{ stage: 'ocr', p50_ms: 1200, p95_ms: 4300 }] });
    }),
  ];
}

describe('DashboardPage', () => {
  it('renders KPI tiles, chart tables and top findings from the API', async () => {
    signInAs('admin');
    const seen = { health: 0 } as { overview?: URLSearchParams; health: number };
    server.use(...handlers(seen));
    renderRoute(<DashboardPage />);

    const kpis = await screen.findByRole('region', { name: 'Key metrics' });
    expect(await within(kpis).findByText('1,234')).toBeInTheDocument();
    expect(within(kpis).getByText('17')).toBeInTheDocument();
    expect(within(kpis).getByText('41.3')).toBeInTheDocument();
    expect(seen.overview?.get('from')).toMatch(/^\d{4}-\d{2}-\d{2}T/);
    expect(seen.overview?.get('to')).toMatch(/^\d{4}-\d{2}-\d{2}T/);

    // Accessible table fallback carries the chart data
    const riskTable = await screen.findByRole('table', { name: 'Risk distribution' });
    expect(within(riskTable).getByText('Critical')).toBeInTheDocument();
    expect(within(riskTable).getByText('34')).toBeInTheDocument();
    const typeTable = screen.getByRole('table', { name: 'Documents by type' });
    expect(within(typeTable).getByText('Invoice')).toBeInTheDocument();

    expect(await screen.findByText(/Duplicate invoice number/)).toBeInTheDocument();
    expect(await screen.findByRole('table', { name: 'Stage latency' })).toHaveTextContent('4.3 s');
    expect(seen.health).toBe(1);
  });

  it('does not request pipeline health for non-admins and shows errors', async () => {
    signInAs('viewer');
    const seen = { health: 0 };
    server.use(...handlers(seen));
    // Registered later, so it takes precedence over the default overview handler.
    server.use(
      http.get(`${API}/dashboard/overview`, () => HttpResponse.json({ error: { code: 'INTERNAL', message: 'Database unavailable', details: {}, request_id: 'r' } }, { status: 500 })),
    );
    renderRoute(<DashboardPage />);
    expect((await screen.findAllByText('Database unavailable')).length).toBeGreaterThan(0);
    expect(await screen.findByText(/Duplicate invoice number/)).toBeInTheDocument();
    expect(seen.health).toBe(0);
  });
});
