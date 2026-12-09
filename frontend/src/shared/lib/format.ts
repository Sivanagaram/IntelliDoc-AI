import type { DocType, DocumentStatus, JobStatus, RiskLevel, StageKey } from '@/shared/api/types';

export function humanize(s: string | null | undefined): string {
  if (!s) return '—';
  const t = s.replace(/_/g, ' ');
  return t.charAt(0).toUpperCase() + t.slice(1);
}

export const DOC_TYPE_LABEL: Record<DocType, string> = {
  invoice: 'Invoice',
  contract: 'Contract',
  bank_statement: 'Bank statement',
  id_document: 'ID document',
  purchase_order: 'Purchase order',
  insurance_claim: 'Insurance claim',
  receipt: 'Receipt',
  letter: 'Letter',
  other: 'Other',
};

export const STAGE_LABEL: Record<StageKey, string> = {
  preprocess: 'Pre-process',
  ocr: 'OCR',
  classify: 'Classify',
  extract: 'Extract',
  embed_index: 'Index',
  risk: 'Risk',
  summarize: 'Summarize',
};

export function docTypeLabel(t: DocType | null | undefined): string {
  return t ? (DOC_TYPE_LABEL[t] ?? humanize(t)) : 'Unclassified';
}

export function statusLabel(s: DocumentStatus | JobStatus): string {
  return humanize(s);
}

export function riskLabel(l: RiskLevel | null | undefined): string {
  return l ? humanize(l) : 'Not assessed';
}

const dtf = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'short' });
const df = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium' });

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : dtf.format(d);
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return '—';
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : df.format(d);
}

export function formatNumber(n: number | null | undefined, digits = 0): string {
  if (n === null || n === undefined || Number.isNaN(n)) return '—';
  return n.toLocaleString(undefined, { maximumFractionDigits: digits, minimumFractionDigits: digits });
}

export function formatPercent(fraction: number | null | undefined, digits = 0): string {
  if (fraction === null || fraction === undefined) return '—';
  return `${(fraction * 100).toFixed(digits)}%`;
}

export function formatBytes(n: number | null | undefined): string {
  if (n === null || n === undefined) return '—';
  const units = ['B', 'KB', 'MB', 'GB'];
  let v = n;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) {
    v /= 1024;
    i += 1;
  }
  return `${v.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function formatMs(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '—';
  return ms >= 1000 ? `${(ms / 1000).toFixed(1)} s` : `${Math.round(ms)} ms`;
}

/** yyyy-mm-dd for <input type="date"> in local time. */
export function toDateInput(d: Date): string {
  const p = (n: number) => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}`;
}

/** Render a field value of unknown shape as text. */
export function fieldValueText(v: unknown): string {
  if (v === null || v === undefined || v === '') return '—';
  if (typeof v === 'string' || typeof v === 'number' || typeof v === 'boolean') return String(v);
  try {
    return JSON.stringify(v);
  } catch {
    return String(v);
  }
}
