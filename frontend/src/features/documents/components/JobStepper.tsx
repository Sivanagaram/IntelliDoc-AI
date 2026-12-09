import { Check, Circle, Loader2, X } from 'lucide-react';
import { STAGE_KEYS, type StageRun } from '@/shared/api/types';
import { cn } from '@/shared/lib/cn';
import { humanize, STAGE_LABEL } from '@/shared/lib/format';
import { StatusBadge } from '@/shared/ui';
import { useJobProgress } from '../api';

function StageIcon({ run }: { run: StageRun | undefined }) {
  const s = run?.status;
  if (s === 'succeeded') return <Check className="h-3.5 w-3.5" aria-hidden="true" />;
  if (s === 'failed' || s === 'cancelled') return <X className="h-3.5 w-3.5" aria-hidden="true" />;
  if (s === 'running') return <Loader2 className="h-3.5 w-3.5 animate-spin" aria-hidden="true" />;
  return <Circle className="h-2.5 w-2.5" aria-hidden="true" />;
}

/** 7-stage pipeline stepper fed by GET /jobs/{id} + SSE /jobs/{id}/events. */
export function JobStepper({ jobId }: { jobId: string }) {
  const { job, live } = useJobProgress(jobId);
  const status = live.status ?? job.data?.status ?? 'queued';
  const running = Object.values(live.stages).find((s) => s?.status === 'running');

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <StatusBadge status={status} />
        {live.documentStatus && <span>Document: {humanize(live.documentStatus)}</span>}
        {live.connectionError && !live.done && <span className="text-destructive">Live updates unavailable</span>}
      </div>
      <ol className="grid grid-cols-7 gap-1" aria-label="Pipeline stages">
        {STAGE_KEYS.map((key) => {
          const run = live.stages[key];
          const st = run?.status ?? 'queued';
          return (
            <li key={key} className="flex flex-col items-center gap-1 text-center" aria-label={`${STAGE_LABEL[key]}: ${humanize(st)}${run?.status === 'running' ? ` ${Math.round(run.progress_pct)}%` : ''}`}>
              <span
                className={cn(
                  'flex h-6 w-6 items-center justify-center rounded-full border',
                  st === 'succeeded' && 'border-green-600 bg-green-600 text-white',
                  st === 'running' && 'border-primary text-primary',
                  (st === 'failed' || st === 'cancelled') && 'border-destructive bg-destructive text-destructive-foreground',
                  st === 'queued' && 'border-border text-muted-foreground',
                )}
              >
                <StageIcon run={run} />
              </span>
              <span className="hidden text-[11px] leading-tight text-muted-foreground sm:block" aria-hidden="true">
                {STAGE_LABEL[key]}
              </span>
            </li>
          );
        })}
      </ol>
      <p className="text-xs text-muted-foreground" aria-live="polite">
        {running ? `${STAGE_LABEL[running.stage]}: ${running.message ?? 'running'} (${Math.round(running.progress_pct)}%)` : live.done ? 'Processing finished.' : ''}
        {live.error ? ` ${live.error}` : ''}
      </p>
    </div>
  );
}
