import { useEffect, useMemo, useState, type FormEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { Search } from 'lucide-react';
import { DOC_TYPES, RISK_LEVELS, SEARCH_MODES, type DocType, type RiskLevel, type SearchMode, type SearchRequest } from '@/shared/api/types';
import { rangeToQuery } from '@/shared/hooks/useDateRange';
import { cn } from '@/shared/lib/cn';
import { docTypeLabel, formatNumber, humanize, riskLabel } from '@/shared/lib/format';
import { viewerLink } from '@/shared/lib/links';
import { Badge, Button, Card, EmptyState, ErrorState, Highlighted, Input, Label, PageHeader, RiskBadge, Skeleton, Spinner } from '@/shared/ui';
import { useSearch } from '../api';

function list<T extends string>(sp: URLSearchParams, key: string, allowed: readonly T[]): T[] {
  return (sp.get(key) ?? '').split(',').filter((v): v is T => (allowed as readonly string[]).includes(v));
}

export function SearchPage() {
  const [sp, setSp] = useSearchParams();
  const q = sp.get('q') ?? '';
  const mode = (SEARCH_MODES as readonly string[]).includes(sp.get('mode') ?? '') ? (sp.get('mode') as SearchMode) : 'hybrid';
  const docTypes = list<DocType>(sp, 'types', DOC_TYPES);
  const risks = list<RiskLevel>(sp, 'risk', RISK_LEVELS);
  const from = sp.get('from') ?? '';
  const to = sp.get('to') ?? '';
  const [input, setInput] = useState(q);
  useEffect(() => setInput(q), [q]);

  const update = (patch: Record<string, string>) => {
    const n = new URLSearchParams(sp);
    Object.entries(patch).forEach(([k, v]) => (v ? n.set(k, v) : n.delete(k)));
    setSp(n, { replace: k(patch) });
  };
  const k = (patch: Record<string, string>) => !('q' in patch);

  const req = useMemo<SearchRequest | null>(() => {
    if (!q.trim()) return null;
    const r = rangeToQuery({ from, to });
    const filters = {
      ...(docTypes.length ? { doc_types: docTypes } : {}),
      ...(risks.length ? { risk_levels: risks } : {}),
      ...(r.from ? { date_from: r.from } : {}),
      ...(r.to ? { date_to: r.to } : {}),
    };
    return { query: q.trim(), mode, k: 20, ...(Object.keys(filters).length ? { filters } : {}) };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q, mode, sp.get('types'), sp.get('risk'), from, to]);
  const search = useSearch(req);

  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    update({ q: input.trim() });
  };
  const toggleIn = (key: string, cur: string[], v: string) => update({ [key]: (cur.includes(v) ? cur.filter((x) => x !== v) : [...cur, v]).join(',') });

  return (
    <div className="space-y-4">
      <PageHeader title="Search" description="Hybrid semantic and keyword search across your documents." />
      <form role="search" onSubmit={onSubmit} className="flex flex-col gap-2 sm:flex-row">
        <label htmlFor="search-q" className="sr-only">
          Search query
        </label>
        <Input id="search-q" type="search" value={input} onChange={(e) => setInput(e.target.value)} placeholder="e.g. invoices with late payment penalties" className="h-10 flex-1" />
        <Button type="submit" size="lg">
          <Search className="h-4 w-4" aria-hidden="true" /> Search
        </Button>
      </form>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-[14rem_minmax(0,1fr)]">
        <aside aria-label="Search options" className="space-y-4">
          <fieldset>
            <legend className="mb-1 text-sm font-medium">Mode</legend>
            <div className="inline-flex rounded-md border p-0.5" role="radiogroup" aria-label="Search mode">
              {SEARCH_MODES.map((m) => (
                <button
                  key={m}
                  type="button"
                  role="radio"
                  aria-checked={mode === m}
                  onClick={() => update({ mode: m === 'hybrid' ? '' : m })}
                  className={cn('rounded px-2.5 py-1 text-xs', mode === m ? 'bg-primary text-primary-foreground' : 'hover:bg-accent')}
                >
                  {humanize(m)}
                </button>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="mb-1 text-sm font-medium">Document type</legend>
            <div className="grid grid-cols-2 gap-1 text-sm lg:grid-cols-1">
              {DOC_TYPES.map((t) => (
                <label key={t} className="flex items-center gap-2">
                  <input type="checkbox" className="h-4 w-4" checked={docTypes.includes(t)} onChange={() => toggleIn('types', docTypes, t)} />
                  {docTypeLabel(t)}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="mb-1 text-sm font-medium">Risk level</legend>
            <div className="grid grid-cols-2 gap-1 text-sm lg:grid-cols-1">
              {RISK_LEVELS.map((l) => (
                <label key={l} className="flex items-center gap-2">
                  <input type="checkbox" className="h-4 w-4" checked={risks.includes(l)} onChange={() => toggleIn('risk', risks, l)} />
                  {riskLabel(l)}
                </label>
              ))}
            </div>
          </fieldset>
          <div className="grid grid-cols-2 gap-2 lg:grid-cols-1">
            <div className="space-y-1">
              <Label htmlFor="s-from">From</Label>
              <Input id="s-from" type="date" value={from} onChange={(e) => update({ from: e.target.value })} />
            </div>
            <div className="space-y-1">
              <Label htmlFor="s-to">To</Label>
              <Input id="s-to" type="date" value={to} onChange={(e) => update({ to: e.target.value })} />
            </div>
          </div>
        </aside>

        <section aria-label="Results" aria-busy={Boolean(req) && search.isFetching} className="min-w-0 space-y-3">
          {!req ? (
            <Card>
              <EmptyState icon={<Search className="h-8 w-8" />} title="Search your documents" description="Ask in natural language or use exact keywords." />
            </Card>
          ) : search.isPending ? (
            <div className="space-y-3">
              <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
                <Spinner className="h-4 w-4" label={null} /> Searching… The first search after start-up can take up to 30 seconds.
              </p>
              <div aria-hidden="true" className="space-y-3" data-testid="search-loading">
                {Array.from({ length: 4 }).map((_, i) => (
                  <Skeleton key={i} className="h-24 w-full" />
                ))}
              </div>
            </div>
          ) : search.error ? (
            <Card>
              <ErrorState error={search.error} onRetry={() => void search.refetch()} />
            </Card>
          ) : search.data.results.length === 0 ? (
            <Card>
              <EmptyState title="No results" description="Try other words, a different mode or fewer filters." />
            </Card>
          ) : (
            <>
              <p className="text-sm text-muted-foreground" aria-live="polite">
                {formatNumber(search.data.results.length)} results in {formatNumber(search.data.took_ms)} ms
              </p>
              <ol className="space-y-3" aria-label="Search results">
                {search.data.results.map((hit) => (
                  <li key={hit.chunk_id}>
                    <Card className="p-4">
                      <div className="flex flex-wrap items-center gap-2">
                        <Link to={viewerLink(hit.document.id, { page: hit.page_number, hl: hit.chunk_id, bbox: hit.bbox })} className="min-w-0 truncate font-medium text-primary hover:underline">
                          {hit.document.filename}
                        </Link>
                        {hit.page_number && <span className="text-xs text-muted-foreground">page {hit.page_number}</span>}
                        <Badge>{docTypeLabel(hit.document.doc_type)}</Badge>
                        <RiskBadge level={hit.document.risk_level} />
                        <span className="ml-auto text-xs tabular-nums text-muted-foreground" title={`dense ${hit.scores.dense ?? '—'} · keyword ${hit.scores.keyword ?? '—'}`}>
                          score {hit.score.toFixed(3)}
                        </span>
                      </div>
                      <p className="mt-2 text-sm leading-relaxed">
                        <Highlighted text={hit.snippet} ranges={hit.highlights} />
                      </p>
                    </Card>
                  </li>
                ))}
              </ol>
            </>
          )}
        </section>
      </div>
    </div>
  );
}
