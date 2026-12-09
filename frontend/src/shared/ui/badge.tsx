import type { HTMLAttributes } from 'react';
import { cn } from '@/shared/lib/cn';
import type { DocumentStatus, FindingStatus, JobStatus, RiskLevel } from '@/shared/api/types';
import { humanize, riskLabel } from '@/shared/lib/format';

export type BadgeTone = 'neutral' | 'info' | 'success' | 'warning' | 'danger' | 'critical';

const TONES: Record<BadgeTone, string> = {
  neutral: 'bg-muted text-foreground border-border',
  info: 'bg-blue-50 text-blue-800 border-blue-200 dark:bg-blue-950 dark:text-blue-200 dark:border-blue-900',
  success: 'bg-green-50 text-green-800 border-green-200 dark:bg-green-950 dark:text-green-200 dark:border-green-900',
  warning: 'bg-amber-50 text-amber-900 border-amber-200 dark:bg-amber-950 dark:text-amber-200 dark:border-amber-900',
  danger: 'bg-orange-50 text-orange-900 border-orange-200 dark:bg-orange-950 dark:text-orange-200 dark:border-orange-900',
  critical: 'bg-red-50 text-red-800 border-red-200 dark:bg-red-950 dark:text-red-200 dark:border-red-900',
};

export function Badge({ tone = 'neutral', className, ...props }: HTMLAttributes<HTMLSpanElement> & { tone?: BadgeTone }) {
  return (
    <span
      className={cn('inline-flex items-center gap-1 whitespace-nowrap rounded-full border px-2 py-0.5 text-xs font-medium', TONES[tone], className)}
      {...props}
    />
  );
}

export const RISK_TONE: Record<RiskLevel, BadgeTone> = { low: 'success', medium: 'warning', high: 'danger', critical: 'critical' };

/** Risk level with an optional 0–100 score. Text, not colour, carries the meaning (WCAG 1.4.1). */
export function RiskBadge({ level, score, className }: { level: RiskLevel | null | undefined; score?: number | null; className?: string }) {
  if (!level) return <Badge className={className}>Not assessed</Badge>;
  return (
    <Badge tone={RISK_TONE[level]} className={className}>
      <span aria-hidden="true" className="h-1.5 w-1.5 rounded-full bg-current" />
      {riskLabel(level)}
      {score !== undefined && score !== null && <span className="tabular-nums opacity-80">· {Math.round(score)}</span>}
    </Badge>
  );
}

const STATUS_TONE: Record<DocumentStatus | JobStatus | FindingStatus, BadgeTone> = {
  uploaded: 'neutral',
  queued: 'neutral',
  processing: 'info',
  running: 'info',
  needs_review: 'warning',
  completed: 'success',
  succeeded: 'success',
  failed: 'critical',
  cancelled: 'neutral',
  open: 'warning',
  confirmed: 'danger',
  dismissed: 'neutral',
};

export function StatusBadge({ status, className }: { status: DocumentStatus | JobStatus | FindingStatus; className?: string }) {
  return (
    <Badge tone={STATUS_TONE[status] ?? 'neutral'} className={className}>
      {humanize(status)}
    </Badge>
  );
}
