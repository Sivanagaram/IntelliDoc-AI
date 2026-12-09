import { useEffect, useMemo, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { REVIEW_REASONS, type ReviewItem, type ReviewReason } from '@/shared/api/types';
import { useCursorPagination } from '@/shared/hooks/useCursorPagination';
import { docTypeLabel, formatDateTime } from '@/shared/lib/format';
import { Badge, ConfidenceBar, DataTable, EmptyState, Label, PageHeader, RiskBadge, Select, StatusBadge, type Column } from '@/shared/ui';
import { useReviewQueue } from '../api';

export const REASON_LABEL: Record<ReviewReason, string> = {
  low_class_conf: 'Low classification confidence',
  low_field_conf: 'Low field confidence',
  critical_risk: 'Critical risk',
};

export function ReviewQueuePage() {
  const [reason, setReason] = useState<ReviewReason | ''>('');
  const pager = useCursorPagination();
  const navigate = useNavigate();
  useEffect(() => pager.reset(), [reason, pager.reset]); // eslint-disable-line react-hooks/exhaustive-deps
  const queue = useReviewQueue({ reason: reason || undefined, cursor: pager.cursor, limit: 25 });

  const columns = useMemo<Column<ReviewItem>[]>(
    () => [
      {
        key: 'doc',
        header: 'Document',
        cell: ({ document: d }) => (
          <Link to={`/review/${d.id}`} className="font-medium hover:underline" onClick={(e) => e.stopPropagation()}>
            {d.filename}
          </Link>
        ),
      },
      {
        key: 'reasons',
        header: 'Reasons',
        cell: ({ reasons }) => (
          <div className="flex flex-wrap gap-1">
            {reasons.map((r) => (
              <Badge key={r} tone={r === 'critical_risk' ? 'critical' : 'warning'}>
                {REASON_LABEL[r] ?? r}
              </Badge>
            ))}
          </div>
        ),
      },
      {
        key: 'type',
        header: 'Type',
        hideBelow: 'sm',
        cell: ({ document: d }) => (
          <div className="space-y-1">
            <span>{docTypeLabel(d.doc_type)}</span>
            <ConfidenceBar value={d.classification_confidence} />
          </div>
        ),
      },
      { key: 'risk', header: 'Risk', hideBelow: 'md', cell: ({ document: d }) => <RiskBadge level={d.risk_level} score={d.risk_score} /> },
      { key: 'status', header: 'Status', hideBelow: 'md', cell: ({ document: d }) => <StatusBadge status={d.status} /> },
      { key: 'created', header: 'Uploaded', hideBelow: 'lg', cell: ({ document: d }) => <span className="text-xs">{formatDateTime(d.created_at)}</span> },
    ],
    [],
  );

  return (
    <div className="space-y-4">
      <PageHeader title="Review queue" description="Documents that need a human check before they are completed." />
      <div className="max-w-xs space-y-1">
        <Label htmlFor="reason">Reason</Label>
        <Select
          id="reason"
          placeholder="All reasons"
          options={REVIEW_REASONS.map((r) => ({ value: r, label: REASON_LABEL[r] }))}
          value={reason}
          onChange={(e) => setReason(e.target.value as ReviewReason | '')}
        />
      </div>
      <DataTable
        caption="Review queue"
        columns={columns}
        rows={queue.data?.items}
        getRowId={(r) => r.document.id}
        loading={queue.isFetching}
        error={queue.error}
        onRetry={() => void queue.refetch()}
        onRowClick={(r) => navigate(`/review/${r.document.id}`)}
        empty={<EmptyState title="The queue is empty" description="Nothing needs review right now." />}
        pagination={{
          page: pager.page,
          hasPrev: pager.hasPrev,
          hasNext: Boolean(queue.data?.next_cursor),
          onPrev: pager.prev,
          onNext: () => pager.next(queue.data?.next_cursor),
          total: queue.data?.total,
        }}
      />
    </div>
  );
}
