import { useState } from 'react';
import { toDateInput } from '@/shared/lib/format';

export interface DateRange {
  from: string;
  to: string;
}

export function defaultRange(days = 30): DateRange {
  const to = new Date();
  const from = new Date();
  from.setDate(to.getDate() - (days - 1));
  return { from: toDateInput(from), to: toDateInput(to) };
}

export function useDateRange(days = 30) {
  return useState<DateRange>(() => defaultRange(days));
}

/** Convert a local date range (inclusive days) to ISO-8601 UTC `from`/`to` query params. */
export function rangeToQuery(r: DateRange): { from?: string; to?: string } {
  const out: { from?: string; to?: string } = {};
  if (r.from) {
    const d = new Date(`${r.from}T00:00:00`);
    if (!Number.isNaN(d.getTime())) out.from = d.toISOString();
  }
  if (r.to) {
    const d = new Date(`${r.to}T23:59:59.999`);
    if (!Number.isNaN(d.getTime())) out.to = d.toISOString();
  }
  return out;
}
