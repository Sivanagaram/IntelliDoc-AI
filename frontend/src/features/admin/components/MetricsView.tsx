import type { ReactNode } from 'react';
import { humanize } from '@/shared/lib/format';

const MAX_DEPTH = 2;

export function formatScalar(v: unknown): string {
  if (v === null || v === undefined) return '—';
  if (typeof v === 'number') {
    if (!Number.isFinite(v)) return String(v);
    if (Number.isInteger(v)) return v.toLocaleString();
    return Math.abs(v) < 10 ? v.toFixed(3) : v.toLocaleString(undefined, { maximumFractionDigits: 2 });
  }
  if (typeof v === 'boolean') return v ? 'yes' : 'no';
  return String(v);
}

function isScalar(v: unknown): boolean {
  return v === null || v === undefined || ['number', 'string', 'boolean'].includes(typeof v);
}

function safeJson(v: unknown): string {
  try {
    return JSON.stringify(v, null, 2);
  } catch {
    return String(v);
  }
}

function MetricValue({ value, depth, label }: { value: unknown; depth: number; label: string }): ReactNode {
  if (isScalar(value)) return <span className="font-medium tabular-nums">{formatScalar(value)}</span>;

  if (Array.isArray(value)) {
    if (value.length <= 8 && value.every(isScalar)) return <span className="font-medium tabular-nums">{value.map(formatScalar).join(', ')}</span>;
    return <JsonDetails value={value} label={label} />;
  }

  if (typeof value === 'object' && value !== null) {
    const entries = Object.entries(value as Record<string, unknown>);
    if (depth >= MAX_DEPTH || entries.length > 24) return <JsonDetails value={value} label={label} />;
    if (entries.length === 0) return <span className="text-muted-foreground">—</span>;
    return (
      <dl className="mt-0.5 space-y-0.5 border-l pl-2">
        {entries.map(([k, v]) => (
          <div key={k} className={isScalar(v) ? 'flex flex-wrap justify-between gap-x-2' : ''}>
            <dt className="text-muted-foreground">{humanize(k)}</dt>
            <dd className="min-w-0 break-words">
              <MetricValue value={v} depth={depth + 1} label={`${label} ${k}`} />
            </dd>
          </div>
        ))}
      </dl>
    );
  }
  return <span>{String(value)}</span>;
}

function JsonDetails({ value, label }: { value: unknown; label: string }) {
  return (
    <details>
      <summary className="cursor-pointer text-primary" aria-label={`Show ${label} as JSON`}>
        JSON
      </summary>
      <pre className="mt-1 max-h-48 max-w-full overflow-auto whitespace-pre-wrap break-all rounded bg-muted p-2 text-[11px]">{safeJson(value)}</pre>
    </details>
  );
}

/**
 * Renders model metrics of any JSON shape: scalars inline, nested objects as indented
 * sub-lists (up to two levels), anything deeper or larger as a collapsible JSON view.
 */
export function MetricsView({ metrics }: { metrics: unknown }) {
  if (metrics === null || metrics === undefined) return null;
  if (typeof metrics !== 'object' || Array.isArray(metrics)) {
    return (
      <div className="text-xs">
        <MetricValue value={metrics} depth={0} label="metrics" />
      </div>
    );
  }
  const entries = Object.entries(metrics as Record<string, unknown>);
  if (!entries.length) return null;
  const scalars = entries.filter(([, v]) => isScalar(v));
  const nested = entries.filter(([, v]) => !isScalar(v));
  return (
    <div className="space-y-2 text-xs">
      {scalars.length > 0 && (
        <dl className="grid grid-cols-2 gap-x-4 gap-y-1 sm:grid-cols-3">
          {scalars.map(([k, v]) => (
            <div key={k} className="min-w-0">
              <dt className="truncate text-muted-foreground" title={k}>
                {humanize(k)}
              </dt>
              <dd className="font-medium tabular-nums">{formatScalar(v)}</dd>
            </div>
          ))}
        </dl>
      )}
      {nested.length > 0 && (
        <dl className="space-y-1.5">
          {nested.map(([k, v]) => (
            <div key={k} className="min-w-0">
              <dt className="font-medium">{humanize(k)}</dt>
              <dd className="min-w-0">
                <MetricValue value={v} depth={1} label={k} />
              </dd>
            </div>
          ))}
        </dl>
      )}
    </div>
  );
}
