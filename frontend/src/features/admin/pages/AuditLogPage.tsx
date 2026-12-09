import { useEffect, useMemo, useState } from 'react';
import type { AuditLog } from '@/shared/api/types';
import { useCursorPagination } from '@/shared/hooks/useCursorPagination';
import { useDebounce } from '@/shared/hooks/useDebounce';
import { rangeToQuery } from '@/shared/hooks/useDateRange';
import { formatDateTime } from '@/shared/lib/format';
import { DataTable, EmptyState, Input, Label, PageHeader, type Column } from '@/shared/ui';
import { useAuditLogs, type AuditFilters } from '../api';

export function AuditLogPage() {
  const [form, setForm] = useState({ action: '', actor_id: '', target_id: '', from: '', to: '' });
  const debounced = useDebounce(form, 400);
  const filters: AuditFilters = {
    action: debounced.action || undefined,
    actor_id: debounced.actor_id || undefined,
    target_id: debounced.target_id || undefined,
    ...rangeToQuery({ from: debounced.from, to: debounced.to }),
  };
  const key = JSON.stringify(filters);
  const pager = useCursorPagination();
  useEffect(() => pager.reset(), [key]); // eslint-disable-line react-hooks/exhaustive-deps
  const logs = useAuditLogs({ ...filters, cursor: pager.cursor });

  const columns = useMemo<Column<AuditLog>[]>(
    () => [
      { key: 'when', header: 'Time', cell: (l) => <span className="whitespace-nowrap text-xs">{formatDateTime(l.created_at)}</span> },
      { key: 'actor', header: 'Actor', cell: (l) => l.actor?.full_name ?? <span className="text-muted-foreground">System</span> },
      { key: 'action', header: 'Action', cell: (l) => <code className="rounded bg-muted px-1 text-xs">{l.action}</code> },
      {
        key: 'target',
        header: 'Target',
        hideBelow: 'md',
        cell: (l) => (
          <span className="text-xs">
            {l.target_type ?? '—'}
            {l.target_id && <span className="block max-w-[12rem] truncate text-muted-foreground" title={l.target_id}>{l.target_id}</span>}
          </span>
        ),
      },
      {
        key: 'meta',
        header: 'Details',
        hideBelow: 'sm',
        cell: (l) =>
          Object.keys(l.metadata ?? {}).length ? (
            <details>
              <summary className="cursor-pointer text-xs text-primary">View</summary>
              <pre className="mt-1 max-w-md overflow-auto whitespace-pre-wrap rounded bg-muted p-2 text-[11px]">{JSON.stringify(l.metadata, null, 2)}</pre>
            </details>
          ) : (
            '—'
          ),
      },
      { key: 'ip', header: 'IP', hideBelow: 'lg', cell: (l) => <span className="text-xs">{l.ip_address ?? '—'}</span> },
    ],
    [],
  );

  const field = (k: keyof typeof form, label: string, type = 'text') => (
    <div className="space-y-1">
      <Label htmlFor={`a-${k}`}>{label}</Label>
      <Input id={`a-${k}`} type={type} value={form[k]} onChange={(e) => setForm((f) => ({ ...f, [k]: e.target.value }))} />
    </div>
  );

  return (
    <div className="space-y-4">
      <PageHeader title="Audit log" description="Immutable record of user actions and LLM data transfers." />
      <section aria-label="Filters" className="grid grid-cols-1 gap-3 rounded-lg border bg-card p-3 sm:grid-cols-2 lg:grid-cols-5">
        {field('action', 'Action')}
        {field('actor_id', 'Actor ID')}
        {field('target_id', 'Target ID')}
        {field('from', 'From', 'date')}
        {field('to', 'To', 'date')}
      </section>
      <DataTable
        caption="Audit log"
        columns={columns}
        rows={logs.data?.items}
        getRowId={(l) => l.id}
        loading={logs.isFetching}
        error={logs.error}
        onRetry={() => void logs.refetch()}
        empty={<EmptyState title="No audit entries" />}
        pagination={{ page: pager.page, hasPrev: pager.hasPrev, hasNext: Boolean(logs.data?.next_cursor), onPrev: pager.prev, onNext: () => pager.next(logs.data?.next_cursor), total: logs.data?.total }}
      />
    </div>
  );
}
