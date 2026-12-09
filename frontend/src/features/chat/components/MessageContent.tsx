import { Link } from 'react-router-dom';
import type { ReactNode } from 'react';
import type { Citation } from '@/shared/api/types';
import { viewerLink } from '@/shared/lib/links';

export function citationHref(c: Citation): string {
  return viewerLink(c.document_id, { page: c.page_number, hl: c.chunk_id, bbox: c.bbox });
}

/** Renders assistant text with `[n]` markers turned into citation chips that deep-link to the viewer. */
export function MessageContent({ content, citations }: { content: string; citations: Citation[] }) {
  const byIndex = new Map(citations.map((c) => [c.index, c]));
  const parts: ReactNode[] = [];
  const re = /\[(\d+)\]/g;
  let last = 0;
  let m: RegExpExecArray | null;
  let i = 0;
  while ((m = re.exec(content))) {
    const n = Number(m[1]);
    const c = byIndex.get(n);
    if (!c) continue;
    if (m.index > last) parts.push(content.slice(last, m.index));
    parts.push(
      <Link
        key={`c${i++}`}
        to={citationHref(c)}
        className="mx-0.5 inline-flex h-5 min-w-5 items-center justify-center rounded bg-primary/10 px-1 align-baseline text-[11px] font-semibold text-primary hover:bg-primary/20"
        aria-label={`Source ${n}: ${c.filename}${c.page_number ? `, page ${c.page_number}` : ''}`}
        title={`${c.filename}${c.page_number ? ` · p.${c.page_number}` : ''}: ${c.snippet}`}
      >
        {n}
      </Link>,
    );
    last = m.index + m[0].length;
  }
  if (last < content.length) parts.push(content.slice(last));
  return <div className="whitespace-pre-wrap break-words text-sm leading-relaxed">{parts}</div>;
}

export function CitationList({ citations }: { citations: Citation[] }) {
  if (!citations.length) return null;
  return (
    <details className="mt-2 text-xs">
      <summary className="cursor-pointer text-muted-foreground">{citations.length} source(s)</summary>
      <ol className="mt-1 space-y-1">
        {citations.map((c) => (
          <li key={`${c.index}-${c.chunk_id}`} className="flex gap-2">
            <span className="font-semibold text-primary">[{c.index}]</span>
            <span className="min-w-0">
              <Link to={citationHref(c)} className="font-medium hover:underline">
                {c.filename}
                {c.page_number ? ` · p.${c.page_number}` : ''}
              </Link>
              <span className="block text-muted-foreground">{c.snippet}</span>
            </span>
          </li>
        ))}
      </ol>
    </details>
  );
}
