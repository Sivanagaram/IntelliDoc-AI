import type { ReactNode } from 'react';
import { ArrowDown, ArrowUp, ArrowUpDown, ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from '@/shared/lib/cn';
import { formatNumber } from '@/shared/lib/format';
import { Button } from './button';
import { EmptyState, ErrorState, Skeleton } from './misc';

export interface Column<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  /** Server sort field; makes the header a sort toggle. */
  sortKey?: string;
  className?: string;
  /** Hide below a breakpoint to keep small screens readable. */
  hideBelow?: 'sm' | 'md' | 'lg';
}

export interface SortState {
  field: string;
  dir: 'asc' | 'desc';
}

export function sortToParam(s: SortState | null | undefined): string | undefined {
  return s ? `${s.field}:${s.dir}` : undefined;
}

export interface DataTableProps<T> {
  caption: string;
  columns: Column<T>[];
  rows: T[] | undefined;
  getRowId: (row: T) => string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  empty?: ReactNode;
  selection?: {
    selected: Set<string>;
    onChange: (next: Set<string>) => void;
  };
  sort?: { value: SortState | null; onChange: (s: SortState) => void };
  pagination?: {
    page: number;
    hasPrev: boolean;
    hasNext: boolean;
    onPrev: () => void;
    onNext: () => void;
    total?: number;
  };
  onRowClick?: (row: T) => void;
  rowClassName?: (row: T) => string | undefined;
}

const HIDE: Record<NonNullable<Column<unknown>['hideBelow']>, string> = {
  sm: 'hidden sm:table-cell',
  md: 'hidden md:table-cell',
  lg: 'hidden lg:table-cell',
};

/** Table with server-side cursor pagination, sort headers and optional row selection. */
export function DataTable<T>({
  caption,
  columns,
  rows,
  getRowId,
  loading,
  error,
  onRetry,
  empty,
  selection,
  sort,
  pagination,
  onRowClick,
  rowClassName,
}: DataTableProps<T>) {
  const ids = rows?.map(getRowId) ?? [];
  const allSelected = selection ? ids.length > 0 && ids.every((id) => selection.selected.has(id)) : false;
  const someSelected = selection ? ids.some((id) => selection.selected.has(id)) : false;

  const toggleAll = () => {
    if (!selection) return;
    const next = new Set(selection.selected);
    if (allSelected) ids.forEach((id) => next.delete(id));
    else ids.forEach((id) => next.add(id));
    selection.onChange(next);
  };
  const toggle = (id: string) => {
    if (!selection) return;
    const next = new Set(selection.selected);
    if (next.has(id)) next.delete(id);
    else next.add(id);
    selection.onChange(next);
  };

  const colSpan = columns.length + (selection ? 1 : 0);

  return (
    <div className="min-w-0 rounded-lg border bg-card">
      {/* `relative` keeps absolutely-positioned descendants (e.g. sr-only labels) inside the
          scroll container; otherwise they escape it and widen the page. */}
      <div className="relative overflow-x-auto" data-testid="table-scroll">
        <table className="w-full text-left text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead className="border-b bg-muted/50 text-xs uppercase tracking-wide text-muted-foreground">
            <tr>
              {selection && (
                <th scope="col" className="w-10 px-3 py-2">
                  <input
                    type="checkbox"
                    aria-label="Select all rows on this page"
                    className="h-4 w-4"
                    checked={allSelected}
                    ref={(el) => {
                      if (el) el.indeterminate = !allSelected && someSelected;
                    }}
                    onChange={toggleAll}
                  />
                </th>
              )}
              {columns.map((c) => {
                const active = sort?.value?.field === c.sortKey;
                const ariaSort = active ? (sort?.value?.dir === 'asc' ? 'ascending' : 'descending') : undefined;
                return (
                  <th key={c.key} scope="col" aria-sort={ariaSort} className={cn('px-3 py-2 font-medium', c.hideBelow && HIDE[c.hideBelow], c.className)}>
                    {c.sortKey && sort ? (
                      <button
                        type="button"
                        className="inline-flex items-center gap-1 uppercase hover:text-foreground"
                        onClick={() =>
                          sort.onChange({ field: c.sortKey as string, dir: active && sort.value?.dir === 'desc' ? 'asc' : 'desc' })
                        }
                      >
                        {c.header}
                        {active ? (
                          sort.value?.dir === 'asc' ? (
                            <ArrowUp className="h-3 w-3" aria-hidden="true" />
                          ) : (
                            <ArrowDown className="h-3 w-3" aria-hidden="true" />
                          )
                        ) : (
                          <ArrowUpDown className="h-3 w-3 opacity-50" aria-hidden="true" />
                        )}
                      </button>
                    ) : (
                      c.header
                    )}
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {loading && !rows ? (
              Array.from({ length: 5 }).map((_, i) => (
                <tr key={i} className="border-b last:border-0">
                  <td colSpan={colSpan} className="px-3 py-3">
                    <Skeleton className="h-5 w-full" />
                  </td>
                </tr>
              ))
            ) : error ? (
              <tr>
                <td colSpan={colSpan}>
                  <ErrorState error={error} onRetry={onRetry} />
                </td>
              </tr>
            ) : !rows || rows.length === 0 ? (
              <tr>
                <td colSpan={colSpan}>{empty ?? <EmptyState title="Nothing here yet" />}</td>
              </tr>
            ) : (
              rows.map((row) => {
                const id = getRowId(row);
                const selected = selection?.selected.has(id) ?? false;
                return (
                  <tr
                    key={id}
                    className={cn(
                      'border-b last:border-0 hover:bg-muted/40',
                      selected && 'bg-accent/60',
                      onRowClick && 'cursor-pointer',
                      rowClassName?.(row),
                    )}
                    onClick={onRowClick ? () => onRowClick(row) : undefined}
                  >
                    {selection && (
                      <td className="px-3 py-2" onClick={(e) => e.stopPropagation()}>
                        <input type="checkbox" aria-label={`Select row ${id}`} className="h-4 w-4" checked={selected} onChange={() => toggle(id)} />
                      </td>
                    )}
                    {columns.map((c) => (
                      <td key={c.key} className={cn('px-3 py-2 align-middle', c.hideBelow && HIDE[c.hideBelow], c.className)}>
                        {c.cell(row)}
                      </td>
                    ))}
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
      {pagination && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-t px-3 py-2 text-sm text-muted-foreground">
          <span aria-live="polite">
            Page {pagination.page}
            {pagination.total !== undefined && <> · {formatNumber(pagination.total)} total</>}
          </span>
          <div className="flex gap-2">
            <Button variant="outline" size="sm" onClick={pagination.onPrev} disabled={!pagination.hasPrev || loading}>
              <ChevronLeft className="h-4 w-4" aria-hidden="true" /> Previous
            </Button>
            <Button variant="outline" size="sm" onClick={pagination.onNext} disabled={!pagination.hasNext || loading}>
              Next <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </Button>
          </div>
        </div>
      )}
    </div>
  );
}
