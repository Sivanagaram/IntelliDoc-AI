import { useState, type ReactNode } from 'react';
import { BarChart3, Table2 } from 'lucide-react';
import { Button, Card, CardHeader, EmptyState, ErrorState, Skeleton } from '@/shared/ui';
import { useTheme } from '@/shared/hooks/useTheme';
import type { RiskLevel } from '@/shared/api/types';

/** Chart colours (dataviz reference palette): status steps for risk, categorical slots for series. */
export function useChartColors() {
  const dark = useTheme((s) => s.theme) === 'dark';
  const risk: Record<RiskLevel, string> = { low: '#0aac23', medium: '#fbb315', high: '#f18a59', critical: '#dc3c3d' };
  return {
    risk,
    series: dark ? ['#338ced', '#e76624'] : ['#257de0', '#f47230'],
    grid: dark ? '#303030' : '#e7e7e7',
    axis: dark ? '#9c9c9c' : '#666666',
    surface: dark ? '#191919' : '#ffffff',
    ink: dark ? '#efefef' : '#191919',
  };
}

export interface TableFallback {
  headers: string[];
  rows: (string | number)[][];
}

/**
 * Card wrapping a chart with loading / error / empty states and an accessible table view
 * (toggle). The chart itself is aria-hidden; the table carries the data for AT users.
 */
export function ChartCard({
  title,
  description,
  loading,
  error,
  onRetry,
  isEmpty,
  table,
  children,
  height = 260,
}: {
  title: string;
  description?: string;
  loading?: boolean;
  error?: unknown;
  onRetry?: () => void;
  isEmpty?: boolean;
  table: TableFallback;
  children: ReactNode;
  height?: number;
}) {
  const [showTable, setShowTable] = useState(false);
  return (
    <Card>
      <CardHeader
        title={title}
        description={description}
        actions={
          !loading && !error && !isEmpty ? (
            <Button variant="ghost" size="sm" aria-pressed={showTable} onClick={() => setShowTable((v) => !v)}>
              {showTable ? <BarChart3 className="h-4 w-4" aria-hidden="true" /> : <Table2 className="h-4 w-4" aria-hidden="true" />}
              {showTable ? 'Chart' : 'Table'}
            </Button>
          ) : undefined
        }
      />
      <div className="p-4">
        {loading ? (
          <Skeleton style={{ height }} className="w-full" />
        ) : error ? (
          <ErrorState error={error} onRetry={onRetry} />
        ) : isEmpty ? (
          <EmptyState title="No data for this period" />
        ) : (
          <>
            {!showTable && (
              <div aria-hidden="true" className="w-full min-w-0 overflow-hidden" style={{ height }}>
                {children}
              </div>
            )}
            <div className={showTable ? 'max-h-80 overflow-auto' : 'sr-only'}>
              <table className="w-full text-sm">
                <caption className="sr-only">{title}</caption>
                <thead>
                  <tr className="border-b text-left text-xs text-muted-foreground">
                    {table.headers.map((h) => (
                      <th key={h} scope="col" className="px-2 py-1.5 font-medium">
                        {h}
                      </th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {table.rows.map((r, i) => (
                    <tr key={i} className="border-b last:border-0">
                      {r.map((c, j) => (
                        <td key={j} className="px-2 py-1.5 tabular-nums">
                          {c}
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </Card>
  );
}
