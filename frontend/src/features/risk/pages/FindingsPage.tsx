import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Check, X } from 'lucide-react';
import { DOC_TYPES, FINDING_STATUSES, RISK_CATEGORIES, RISK_LEVELS, type DocType, type FindingStatus, type FindingWithDoc, type RiskLevel } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';
import { useCursorPagination } from '@/shared/hooks/useCursorPagination';
import { docTypeLabel, formatDateTime, humanize, riskLabel } from '@/shared/lib/format';
import { viewerLink } from '@/shared/lib/links';
import { Badge, Button, DataTable, EmptyState, Label, PageHeader, RiskBadge, Select, StatusBadge, enumOptions, toast, type Column } from '@/shared/ui';
import { findingDocumentId, useFindings, useUpdateFindings } from '../api';

export function FindingsPage() {
  const [sp, setSp] = useSearchParams();
  const { can } = useAuth();
  const canReview = can('reviewer');
  const navigate = useNavigate();
  const pager = useCursorPagination();
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const update = useUpdateFindings();

  const filters = {
    status: (sp.get('status') ?? 'open') as FindingStatus | '',
    severity: (sp.get('severity') || undefined) as RiskLevel | undefined,
    category: sp.get('category') || undefined,
    doc_type: (sp.get('doc_type') || undefined) as DocType | undefined,
    document_id: sp.get('document_id') || undefined,
  };
  const key = JSON.stringify(filters);
  useEffect(() => {
    pager.reset();
    setSelected(new Set());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  const findings = useFindings({ ...filters, status: filters.status || undefined, cursor: pager.cursor, limit: 25 });

  const set = (k: string, v: string) => {
    const n = new URLSearchParams(sp);
    n.set(k, v);
    if (!v && k !== 'status') n.delete(k);
    setSp(n, { replace: true });
  };

  const bulk = async (status: 'confirmed' | 'dismissed') => {
    const ids = [...selected];
    const res = await update.mutateAsync({ ids, body: { status } });
    const failed = res.filter((r) => r.status === 'rejected').length;
    if (failed) toast.error(new Error(`${failed} of ${ids.length} failed`), 'Update');
    else toast.success(`${ids.length} finding(s) ${status}`);
    setSelected(new Set());
  };

  const columns = useMemo<Column<FindingWithDoc>[]>(
    () => [
      { key: 'sev', header: 'Severity', cell: (f) => <RiskBadge level={f.severity} /> },
      {
        key: 'title',
        header: 'Finding',
        cell: (f) => (
          <div className="min-w-[12rem]">
            <Link to={`/risk/findings/${f.id}${findingDocumentId(f) ? `?document=${findingDocumentId(f)}` : ''}`} state={{ finding: f }} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
              {f.title}
            </Link>
            <p className="text-xs text-muted-foreground">
              {f.code} · {humanize(f.source)}
            </p>
          </div>
        ),
      },
      { key: 'cat', header: 'Category', hideBelow: 'sm', cell: (f) => <Badge>{humanize(f.category)}</Badge> },
      {
        key: 'doc',
        header: 'Document',
        hideBelow: 'md',
        cell: (f) => {
          const docId = findingDocumentId(f);
          const ev = f.evidence[0];
          return docId ? (
            <Link to={viewerLink(docId, { page: ev?.page_number, bbox: ev?.bbox })} className="text-primary hover:underline" onClick={(e) => e.stopPropagation()}>
              {f.document?.filename ?? 'Open document'}
            </Link>
          ) : (
            '—'
          );
        },
      },
      { key: 'status', header: 'Status', cell: (f) => <StatusBadge status={f.status} /> },
      { key: 'when', header: 'Created', hideBelow: 'lg', cell: (f) => <span className="text-xs">{formatDateTime(f.created_at ?? f.status_at)}</span> },
    ],
    [],
  );

  return (
    <div className="space-y-4">
      <PageHeader title="Risk findings" description="Review and triage risk signals across documents." actions={can('analyst') && <Button variant="outline" asChild><Link to="/risk/rules">Manage rules</Link></Button>} />
      <section aria-label="Filters" className="grid grid-cols-1 gap-3 rounded-lg border bg-card p-3 min-[480px]:grid-cols-2 lg:grid-cols-4">
        <div className="space-y-1">
          <Label htmlFor="f-status">Status</Label>
          <Select id="f-status" placeholder="All" options={enumOptions(FINDING_STATUSES, humanize)} value={filters.status} onChange={(e) => set('status', e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="f-sev">Severity</Label>
          <Select id="f-sev" placeholder="All" options={enumOptions(RISK_LEVELS, riskLabel)} value={filters.severity ?? ''} onChange={(e) => set('severity', e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="f-cat">Category</Label>
          <Select id="f-cat" placeholder="All" options={enumOptions(RISK_CATEGORIES, humanize)} value={filters.category ?? ''} onChange={(e) => set('category', e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="f-type">Document type</Label>
          <Select id="f-type" placeholder="All" options={enumOptions(DOC_TYPES, docTypeLabel)} value={filters.doc_type ?? ''} onChange={(e) => set('doc_type', e.target.value)} />
        </div>
      </section>

      {canReview && selected.size > 0 && (
        <div role="region" aria-label="Bulk actions" className="flex flex-wrap items-center gap-2 rounded-lg border bg-accent/50 px-3 py-2 text-sm">
          <span className="font-medium">{selected.size} selected</span>
          <Button size="sm" variant="outline" loading={update.isPending} onClick={() => void bulk('confirmed')}>
            <Check className="h-4 w-4" aria-hidden="true" /> Confirm
          </Button>
          <Button size="sm" variant="outline" loading={update.isPending} onClick={() => void bulk('dismissed')}>
            <X className="h-4 w-4" aria-hidden="true" /> Dismiss
          </Button>
        </div>
      )}

      <DataTable
        caption="Risk findings"
        columns={columns}
        rows={findings.data?.items}
        getRowId={(f) => f.id}
        loading={findings.isFetching}
        error={findings.error}
        onRetry={() => void findings.refetch()}
        selection={canReview ? { selected, onChange: setSelected } : undefined}
        onRowClick={(f) => navigate(`/risk/findings/${f.id}${findingDocumentId(f) ? `?document=${findingDocumentId(f)}` : ''}`, { state: { finding: f } })}
        empty={<EmptyState title="No findings match" description="Try another status or severity." />}
        pagination={{
          page: pager.page,
          hasPrev: pager.hasPrev,
          hasNext: Boolean(findings.data?.next_cursor),
          onPrev: pager.prev,
          onNext: () => pager.next(findings.data?.next_cursor),
          total: findings.data?.total,
        }}
      />
    </div>
  );
}
