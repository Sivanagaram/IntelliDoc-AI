import type { BBox } from '@/shared/api/types';
import { bboxToParam } from './bbox';

/**
 * Viewer deep link (F-1: features reach each other only through route URLs).
 * `/documents/:id?page=&hl=&bbox=`; `bbox` is an assumed extra param that carries the
 * highlight rectangle because 04 has no endpoint to look a chunk up by id.
 */
export function viewerLink(documentId: string, opts: { page?: number | null; hl?: string | null; bbox?: BBox | null } = {}): string {
  const sp = new URLSearchParams();
  if (opts.page) sp.set('page', String(opts.page));
  if (opts.hl) sp.set('hl', opts.hl);
  const b = bboxToParam(opts.bbox);
  if (b) sp.set('bbox', b);
  const q = sp.toString();
  return `/documents/${documentId}${q ? `?${q}` : ''}`;
}

export const routes = {
  dashboard: '/',
  documents: '/documents',
  review: '/review',
  reviewDocument: (id: string) => `/review/${id}`,
  risk: '/risk',
  riskFinding: (id: string, documentId?: string | null) => `/risk/findings/${id}${documentId ? `?document=${documentId}` : ''}`,
  riskRules: '/risk/rules',
  search: '/search',
  chat: '/chat',
  chatSession: (id: string) => `/chat/${id}`,
  login: '/login',
} as const;
