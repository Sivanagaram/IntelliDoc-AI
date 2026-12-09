import { useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { JOB_STATUSES, STAGE_KEYS, type Job, type JobStatus } from '@/shared/api/types';
import { useCursorPagination } from '@/shared/hooks/useCursorPagination';
import { formatDateTime, humanize, STAGE_LABEL } from '@/shared/lib/format';
import { Button, DataTable, EmptyState, Label, PageHeader, Select, StatusBadge, enumOptions, toast, type Column } from '@/shared/ui';
import { useCancelJob, useJobs } from '../api';

function StageDots({ job }: { job: Job }) {
  const by = new Map(job.stages.map((s) => [s.stage, s]));
  return (
    <ol className="relative flex gap-1" aria-label="Stages">
      {STAGE_KEYS.map((k) => {
        const s = by.get(k);
        const st = s?.status ?? 'queued';
        const color = st === 'succeeded' ? 'bg-green-600' : st === 'running' ? 'bg-primary animate-pulse' : st === 'failed' ? 'bg-destructive' : 'bg-muted-foreground/30';
        return (
          <li key={k} title={`${STAGE_LABEL[k]}: ${humanize(st)}`} className={`h-2.5 w-2.5 rounded-full ${color}`}>
            <span className="sr-only">
              {STAGE_LABEL[k]}: {humanize(st)}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

export function JobsPage() {
  const [status, setStatus] = useState<JobStatus | ''>('');
  const pager = useCursorPagination();
  useEffect(() => pager.reset(), [status]); // eslint-disable-line react-hooks/exhaustive-deps
  const jobs = useJobs({ status: status || undefined, cursor: pager.cursor });
  const cancel = useCancelJob();

  const columns = useMemo<Column<Job>[]>(
    () => [
      { key: 'id', header: 'Job', cell: (j) => <code className="text-xs" title={j.id}>{j.id.slice(0, 8)}</code> },
      { key: 'doc', header: 'Document', cell: (j) => <Link to={`/documents/${j.document_id}`} className="text-primary hover:underline">Open</Link> },
      { key: 'status', header: 'Status', cell: (j) => <StatusBadge status={j.status} /> },
      { key: 'stages', header: 'Stages', hideBelow: 'sm', cell: (j) => <StageDots job={j} /> },
      { key: 'attempts', header: 'Attempts', hideBelow: 'lg', cell: (j) => <span className="tabular-nums">{j.attempts}</span> },
      { key: 'created', header: 'Created', hideBelow: 'lg', cell: (j) => <span className="text-xs">{formatDateTime(j.created_at)}</span> },
      { key: 'error', header: 'Error', hideBelow: 'lg', cell: (j) => <span className="line-clamp-2 max-w-xs text-xs text-destructive">{j.error ?? ''}</span> },
      {
        key: 'actions',
        header: <span className="sr-only">Actions</span>,
        cell: (j) =>
          j.status === 'queued' || j.status === 'running' ? (
            <Button size="sm" variant="outline" disabled={cancel.isPending} onClick={() => cancel.mutate(j.id, { onSuccess: () => toast.success('Job cancelled'), onError: (e) => toast.error(e) })}>
              Cancel
            </Button>
          ) : null,
      },
    ],
    [cancel],
  );

  return (
    <div className="space-y-4">
      <PageHeader title="Job queue" description="Pipeline jobs across the organisation. Refreshes every 10 seconds." />
      <div className="w-48 space-y-1">
        <Label htmlFor="j-status">Status</Label>
        <Select id="j-status" placeholder="All" options={enumOptions(JOB_STATUSES, humanize)} value={status} onChange={(e) => setStatus(e.target.value as JobStatus | '')} />
      </div>
      <DataTable
        caption="Jobs"
        columns={columns}
        rows={jobs.data?.items}
        getRowId={(j) => j.id}
        loading={jobs.isPending}
        error={jobs.error}
        onRetry={() => void jobs.refetch()}
        empty={<EmptyState title="No jobs" />}
        pagination={{ page: pager.page, hasPrev: pager.hasPrev, hasNext: Boolean(jobs.data?.next_cursor), onPrev: pager.prev, onNext: () => pager.next(jobs.data?.next_cursor), total: jobs.data?.total }}
      />
    </div>
  );
}
