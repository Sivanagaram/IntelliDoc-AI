import { render, screen } from '@testing-library/react';
import { http, HttpResponse } from 'msw';
import { describe, expect, it } from 'vitest';
import { API, server } from '@/test/server';
import { renderRoute, signInAs } from '@/test/utils';
import { formatScalar, MetricsView } from '../components/MetricsView';
import { ModelsPage } from '../pages/ModelsPage';

const base = { framework: 'sklearn', is_active: false, activated_at: null, created_at: '2026-12-08T09:00:00Z' };

describe('ModelsPage', () => {
  it('renders nested metrics of any shape without crashing, including unknown tasks', async () => {
    signInAs('admin');
    server.use(
      http.get(`${API}/models`, () =>
        HttpResponse.json([
          {
            ...base,
            id: 'm1',
            name: 'anomaly-iforest',
            task: 'anomaly',
            version: '1',
            is_active: true,
            metrics: { contamination: 0.05, n_samples: 1200, per_doc_type: { invoice: { auc: 0.91 }, bank_statement: 0.88, purchase_order: null } },
          },
          {
            ...base,
            id: 'm2',
            name: 'clause-risk',
            task: 'text_risk',
            version: '3',
            metrics: { macro_f1: 0.8123, per_label: { penalty: { f1: 0.7, support: 12 }, exclusivity: { f1: 0.9, support: 4, deep: { deeper: [1, 2] } } }, labels: ['penalty', 'exclusivity'], notes: 'ok', ok: true },
          },
          { ...base, id: 'm3', name: 'paddle', task: 'ocr', version: '2.8', metrics: { cer: 0.031, history: [{ e: 1 }, { e: 2 }] } },
        ]),
      ),
    );
    renderRoute(<ModelsPage />);
    expect(await screen.findByText('anomaly-iforest')).toBeInTheDocument();
    expect(screen.getByText('Per doc type')).toBeInTheDocument();
    expect(screen.getByText('Bank statement')).toBeInTheDocument();
    expect(screen.getByText('0.880')).toBeInTheDocument();
    expect(screen.getByText('Penalty')).toBeInTheDocument();
    expect(screen.getByText('0.812')).toBeInTheDocument();
    expect(screen.getByText('penalty, exclusivity')).toBeInTheDocument();
    // ocr is listed as its own task group; deep structures collapse to a JSON view
    expect(screen.getByText('paddle')).toBeInTheDocument();
    expect(screen.getAllByText('JSON').length).toBeGreaterThan(0);
  });
});

describe('MetricsView', () => {
  it('copes with non-object metrics', () => {
    const { container } = render(<MetricsView metrics={[1, 2, 3]} />);
    expect(container).toHaveTextContent('1, 2, 3');
    render(<MetricsView metrics={null} />);
    render(<MetricsView metrics={'raw'} />);
  });
  it('formats scalars', () => {
    expect(formatScalar(0.12345)).toBe('0.123');
    expect(formatScalar(1200)).toBe('1,200');
    expect(formatScalar(true)).toBe('yes');
    expect(formatScalar(null)).toBe('—');
  });
});
