import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { RefreshCw, Trash2, Upload } from 'lucide-react';
import { DOC_TYPES, DOCUMENT_STATUSES, RISK_LEVELS, type DocumentListParams, type DocumentStatus, type DocType, type DocumentSummary, type RiskLevel } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';
import { useCursorPagination } from '@/shared/hooks/useCursorPagination';
import { useDebounce } from '@/shared/hooks/useDebounce';
import { rangeToQuery } from '@/shared/hooks/useDateRange';
import { docTypeLabel, formatDateTime, humanize, riskLabel } from '@/shared/lib/format';
import {
  Badge,
  Button,
  ConfidenceBar,
  ConfirmDialog,
  DataTable,
  EmptyState,
  FileIcon,
  Input,
  Label,
  PageHeader,
  RiskBadge,
  Select,
  StatusBadge,
  enumOptions,
  sortToParam,
  toast,
  type Column,
  type SortState,
} from '@/shared/ui';
import { useBulkDelete, useBulkReprocess, useDocuments } from '../api';
import { UploadPanel } from '../components/UploadPanel';

const PAGE_SIZE = 25;

function parseSort(s: string | null): SortState {
  if (!s) return { field: 'created_at', dir: 'desc' };
  const [field, dir] = s.split(':');
  return { field: field || 'created_at', dir: dir === 'asc' ? 'asc' : 'desc' };
}

export function DocumentsPage() {
  const { can } = useAuth();
  const canWrite = can('analyst');
  const navigate = useNavigate();
  const [sp, setSp] = useSearchParams();
  const [showUpload, setShowUpload] = useState(false);
  const [qInput, setQInput] = useState(sp.get('q') ?? '');
  const q = useDebounce(qInput, 350);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [confirmDelete, setConfirmDelete] = useState(false);
  const pager = useCursorPagination();

  const setParam = (k: string, v: string) => {
    const next = new URLSearchParams(sp);
    if (v) next.set(k, v);
    else next.delete(k);
    setSp(next, { replace: true });
  };

  useEffect(() => {
    if ((sp.get('q') ?? '') !== q) setParam('q', q);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q]);

  const sort = parseSort(sp.get('sort'));
  const filters = {
    status: (sp.get('status') || undefined) as DocumentStatus | undefined,
    doc_type: (sp.get('doc_type') || undefined) as DocType | undefined,
    risk_level: (sp.get('risk_level') || undefined) as RiskLevel | undefined,
    tag: sp.get('tag') || undefined,
    q: sp.get('q') || undefined,
    ...rangeToQuery({ from: sp.get('from') ?? '', to: sp.get('to') ?? '' }),
    sort: sortToParam(sort),
  };
  const filterKey = JSON.stringify(filters);
  useEffect(() => {
    pager.reset();
    setSelected(new Set());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [filterKey]);

  const params: DocumentListParams = { ...filters, limit: PAGE_SIZE, cursor: pager.cursor };
  const list = useDocuments(params);
  const reprocess = useBulkReprocess();
  const del = useBulkDelete();

  const ids = [...selected];
  const runBulk = async (kind: 'reprocess' | 'delete') => {
    const m = kind === 'reprocess' ? reprocess : del;
    const results = await m.mutateAsync(ids);
    const failed = results.filter((r) => r.status === 'rejected').length;
    if (failed) toast.error(new Error(`${failed} of ${ids.length} failed`), kind === 'reprocess' ? 'Reprocess' : 'Delete');
    else toast.success(kind === 'reprocess' ? `Reprocessing ${ids.length} document(s)` : `Deleted ${ids.length} document(s)`);
    setSelected(new Set());
    setConfirmDelete(false);
  };

  const columns = useMemo<Column<DocumentSummary>[]>(
    () => [
      {
        key: 'filename',
        header: 'Document',
        sortKey: 'filename',
        cell: (d) => (
          <div className="flex min-w-[10rem] items-center gap-2">
            <FileIcon mime={d.mime_type} className="text-muted-foreground" />
            <div className="min-w-0">
              <Link to={`/documents/${d.id}`} className="block truncate font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
                {d.filename}
              </Link>
              {d.tags.length > 0 && (
                <div className="mt-0.5 flex flex-wrap gap-1">
                  {d.tags.slice(0, 3).map((t) => (
                    <Badge key={t} className="px-1.5 py-0 text-[10px]">
                      {t}
                    </Badge>
                  ))}
                </div>
              )}
            </div>
          </div>
        ),
      },
      { key: 'status', header: 'Status', cell: (d) => <StatusBadge status={d.status} /> },
      {
        key: 'doc_type',
        header: 'Type',
        hideBelow: 'sm',
        cell: (d) => (
          <div className="space-y-1">
            <span>{docTypeLabel(d.doc_type)}</span>
            {d.classification_confidence !== null && <ConfidenceBar value={d.classification_confidence} label="Classification confidence" />}
          </div>
        ),
      },
      { key: 'risk', header: 'Risk', sortKey: 'risk_score', cell: (d) => <RiskBadge level={d.risk_level} score={d.risk_score} /> },
      { key: 'findings', header: 'Open findings', hideBelow: 'md', cell: (d) => <span className="tabular-nums">{d.open_findings}</span> },
      { key: 'pages', header: 'Pages', hideBelow: 'lg', cell: (d) => <span className="tabular-nums">{d.page_count ?? '—'}</span> },
      { key: 'uploaded', header: 'Uploaded', sortKey: 'created_at', hideBelow: 'md', cell: (d) => <span className="whitespace-nowrap text-xs">{formatDateTime(d.created_at)}<br /><span className="text-muted-foreground">{d.uploaded_by.full_name}</span></span> },
    ],
    [],
  );

  const hasFilters = ['status', 'doc_type', 'risk_level', 'tag', 'q', 'from', 'to'].some((k) => sp.get(k));

  return (
    <div className="space-y-4">
      <PageHeader
        title="Documents"
        description="Upload, track and open documents."
        actions={
          canWrite && (
            <Button onClick={() => setShowUpload((v) => !v)} aria-expanded={showUpload}>
              <Upload className="h-4 w-4" aria-hidden="true" /> {showUpload ? 'Hide upload' : 'Upload'}
            </Button>
          )
        }
      />
      {canWrite && showUpload && <UploadPanel />}

      <section aria-label="Filters" className="grid grid-cols-1 gap-3 rounded-lg border bg-card p-3 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-8">
        <div className="space-y-1 sm:col-span-2">
          <Label htmlFor="doc-q">Search</Label>
          <Input id="doc-q" type="search" placeholder="Filename or text" value={qInput} onChange={(e) => setQInput(e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="doc-status">Status</Label>
          <Select id="doc-status" placeholder="All" options={enumOptions(DOCUMENT_STATUSES, humanize)} value={sp.get('status') ?? ''} onChange={(e) => setParam('status', e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="doc-type">Type</Label>
          <Select id="doc-type" placeholder="All" options={enumOptions(DOC_TYPES, docTypeLabel)} value={sp.get('doc_type') ?? ''} onChange={(e) => setParam('doc_type', e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="doc-risk">Risk</Label>
          <Select id="doc-risk" placeholder="All" options={enumOptions(RISK_LEVELS, riskLabel)} value={sp.get('risk_level') ?? ''} onChange={(e) => setParam('risk_level', e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="doc-tag">Tag</Label>
          <Input id="doc-tag" value={sp.get('tag') ?? ''} onChange={(e) => setParam('tag', e.target.value.trim())} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="doc-from">From</Label>
          <Input id="doc-from" type="date" value={sp.get('from') ?? ''} onChange={(e) => setParam('from', e.target.value)} />
        </div>
        <div className="space-y-1">
          <Label htmlFor="doc-to">To</Label>
          <Input id="doc-to" type="date" value={sp.get('to') ?? ''} onChange={(e) => setParam('to', e.target.value)} />
        </div>
      </section>

      {canWrite && selected.size > 0 && (
        <div role="region" aria-label="Bulk actions" className="flex flex-wrap items-center gap-2 rounded-lg border bg-accent/50 px-3 py-2 text-sm">
          <span className="font-medium">{selected.size} selected</span>
          <Button size="sm" variant="outline" loading={reprocess.isPending} onClick={() => void runBulk('reprocess')}>
            <RefreshCw className="h-4 w-4" aria-hidden="true" /> Reprocess
          </Button>
          <Button size="sm" variant="destructive" onClick={() => setConfirmDelete(true)}>
            <Trash2 className="h-4 w-4" aria-hidden="true" /> Delete
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setSelected(new Set())}>
            Clear selection
          </Button>
        </div>
      )}

      <DataTable
        caption="Documents"
        columns={columns}
        rows={list.data?.items}
        getRowId={(d) => d.id}
        loading={list.isFetching}
        error={list.error}
        onRetry={() => void list.refetch()}
        selection={canWrite ? { selected, onChange: setSelected } : undefined}
        sort={{ value: sort, onChange: (s) => setParam('sort', sortToParam(s) ?? '') }}
        onRowClick={(d) => navigate(`/documents/${d.id}`)}
        pagination={{
          page: pager.page,
          hasPrev: pager.hasPrev,
          hasNext: Boolean(list.data?.next_cursor),
          onPrev: pager.prev,
          onNext: () => pager.next(list.data?.next_cursor),
          total: list.data?.total,
        }}
        empty={
          hasFilters ? (
            <EmptyState title="No documents match these filters" action={<Button variant="outline" size="sm" onClick={() => { setQInput(''); setSp(new URLSearchParams(), { replace: true }); }}>Clear filters</Button>} />
          ) : (
            <EmptyState
              title="No documents yet"
              description={canWrite ? 'Upload your first documents to start processing.' : 'Documents uploaded by your team will appear here.'}
              action={canWrite ? <Button onClick={() => setShowUpload(true)}>Upload documents</Button> : undefined}
            />
          )
        }
      />

      <ConfirmDialog
        open={confirmDelete}
        onOpenChange={setConfirmDelete}
        title={`Delete ${selected.size} document(s)?`}
        description="Deleted documents are removed from lists, search and chat."
        confirmLabel="Delete"
        destructive
        loading={del.isPending}
        onConfirm={() => void runBulk('delete')}
      />
    </div>
  );
}
