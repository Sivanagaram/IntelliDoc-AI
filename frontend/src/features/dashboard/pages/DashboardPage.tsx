import { Link } from 'react-router-dom';
import { AlertOctagon, CheckCircle2, ClipboardCheck, FileText, Gauge } from 'lucide-react';
import { Bar, BarChart, CartesianGrid, Cell, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { DOC_TYPES, RISK_LEVELS } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';
import { rangeToQuery, useDateRange } from '@/shared/hooks/useDateRange';
import { docTypeLabel, formatDate, formatMs, formatNumber, riskLabel, STAGE_LABEL } from '@/shared/lib/format';
import { Card, CardHeader, DateRangePicker, EmptyState, ErrorState, KpiTile, PageHeader, RiskBadge, Skeleton } from '@/shared/ui';
import { useOverview, usePipelineHealth, useRiskTrend, useTopFindings } from '../api';
import { ChartCard, useChartColors } from '../components/ChartCard';

export function DashboardPage() {
  const [range, setRange] = useDateRange(30);
  const q = rangeToQuery(range);
  const { can } = useAuth();
  const isAdmin = can('admin');
  const overview = useOverview(q);
  const trend = useRiskTrend(q);
  const top = useTopFindings(10);
  const health = usePipelineHealth(isAdmin);
  const colors = useChartColors();

  const tooltipStyle = {
    contentStyle: { background: colors.surface, border: `1px solid ${colors.grid}`, borderRadius: 6, color: colors.ink, fontSize: 12 },
    cursor: { fill: colors.grid, opacity: 0.4 },
  };
  const axisProps = { stroke: colors.axis, tick: { fill: colors.axis, fontSize: 12 }, tickLine: false, axisLine: false };

  const o = overview.data;
  const byRisk = RISK_LEVELS.map((l) => ({ level: l, label: riskLabel(l), count: o?.by_risk[l] ?? 0 }));
  const byType = DOC_TYPES.map((t) => ({ type: t, label: docTypeLabel(t), count: o?.by_type[t] ?? 0 }))
    .filter((d) => d.count > 0)
    .sort((a, b) => b.count - a.count);
  const buckets = (trend.data?.buckets ?? []).map((b) => ({ ...b, label: formatDate(b.t) }));
  const trendEmpty = buckets.every((b) => b.low + b.medium + b.high + b.critical === 0);

  return (
    <div className="min-w-0 space-y-6">
      <PageHeader title="Dashboard" description="Processing volume, risk and review workload." actions={<DateRangePicker value={range} onChange={setRange} />} />

      {overview.error ? (
        <Card>
          <ErrorState error={overview.error} onRetry={() => void overview.refetch()} />
        </Card>
      ) : (
        <section aria-label="Key metrics" className="grid grid-cols-1 gap-3 min-[420px]:grid-cols-2 lg:grid-cols-5">
          <KpiTile label="Documents" value={formatNumber(o?.documents_total)} icon={<FileText className="h-4 w-4" />} loading={overview.isPending} hint="In selected range" />
          <KpiTile label="Processed today" value={formatNumber(o?.processed_today)} icon={<CheckCircle2 className="h-4 w-4" />} loading={overview.isPending} />
          <KpiTile
            label="Needs review"
            value={formatNumber(o?.needs_review)}
            icon={<ClipboardCheck className="h-4 w-4" />}
            loading={overview.isPending}
            tone={o && o.needs_review > 0 ? 'warning' : 'default'}
            hint={can('reviewer') ? <Link className="underline underline-offset-2" to="/review">Open review queue</Link> : undefined}
          />
          <KpiTile label="Failed" value={formatNumber(o?.failed)} icon={<AlertOctagon className="h-4 w-4" />} loading={overview.isPending} tone={o && o.failed > 0 ? 'danger' : 'default'} />
          <KpiTile label="Avg. risk score" value={formatNumber(o?.avg_risk_score, 1)} icon={<Gauge className="h-4 w-4" />} loading={overview.isPending} hint="0–100" />
        </section>
      )}

      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-2">
        <ChartCard
          title="Risk distribution"
          description="Documents by risk level"
          loading={overview.isPending}
          error={overview.error}
          onRetry={() => void overview.refetch()}
          isEmpty={byRisk.every((d) => d.count === 0)}
          table={{ headers: ['Risk level', 'Documents'], rows: byRisk.map((d) => [d.label, d.count]) }}
        >
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={byRisk} margin={{ top: 16, right: 8, left: -16, bottom: 0 }}>
              <CartesianGrid vertical={false} stroke={colors.grid} />
              <XAxis dataKey="label" {...axisProps} />
              <YAxis allowDecimals={false} {...axisProps} />
              <Tooltip {...tooltipStyle} />
              <Bar dataKey="count" name="Documents" radius={[4, 4, 0, 0]} maxBarSize={48} label={{ position: 'top', fill: colors.axis, fontSize: 12 }}>
                {byRisk.map((d) => (
                  <Cell key={d.level} fill={colors.risk[d.level]} />
                ))}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard
          title="Documents by type"
          loading={overview.isPending}
          error={overview.error}
          onRetry={() => void overview.refetch()}
          isEmpty={byType.length === 0}
          table={{ headers: ['Type', 'Documents'], rows: byType.map((d) => [d.label, d.count]) }}
        >
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={byType} layout="vertical" margin={{ top: 0, right: 32, left: 8, bottom: 0 }}>
              <CartesianGrid horizontal={false} stroke={colors.grid} />
              <XAxis type="number" allowDecimals={false} {...axisProps} />
              <YAxis type="category" dataKey="label" width={110} {...axisProps} />
              <Tooltip {...tooltipStyle} />
              <Bar dataKey="count" name="Documents" fill={colors.series[0]} radius={[0, 4, 4, 0]} maxBarSize={22} label={{ position: 'right', fill: colors.axis, fontSize: 12 }} />
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>

      <ChartCard
        title="Risk trend"
        description="Assessed documents per day by risk level"
        loading={trend.isPending}
        error={trend.error}
        onRetry={() => void trend.refetch()}
        isEmpty={buckets.length === 0 || trendEmpty}
        height={280}
        table={{
          headers: ['Date', 'Low', 'Medium', 'High', 'Critical'],
          rows: buckets.map((b) => [b.label, b.low, b.medium, b.high, b.critical]),
        }}
      >
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={buckets} margin={{ top: 8, right: 8, left: -16, bottom: 0 }}>
            <CartesianGrid vertical={false} stroke={colors.grid} />
            <XAxis dataKey="label" {...axisProps} minTickGap={24} />
            <YAxis allowDecimals={false} {...axisProps} />
            <Tooltip {...tooltipStyle} />
            <Legend wrapperStyle={{ fontSize: 12, color: colors.axis }} />
            {RISK_LEVELS.map((l, i) => (
              <Bar
                key={l}
                dataKey={l}
                name={riskLabel(l)}
                stackId="risk"
                fill={colors.risk[l]}
                stroke={colors.surface}
                strokeWidth={1}
                radius={i === RISK_LEVELS.length - 1 ? [4, 4, 0, 0] : undefined}
              />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>

      <div className="grid min-w-0 grid-cols-1 gap-4 lg:grid-cols-2">
        <Card>
          <CardHeader title="Top findings" description="Most frequent risk findings" actions={<Link to="/risk" className="text-sm text-primary underline-offset-4 hover:underline">All findings</Link>} />
          {top.isPending ? (
            <div className="space-y-2 p-4">
              {Array.from({ length: 4 }).map((_, i) => (
                <Skeleton key={i} className="h-6 w-full" />
              ))}
            </div>
          ) : top.error ? (
            <ErrorState error={top.error} onRetry={() => void top.refetch()} />
          ) : !top.data?.items.length ? (
            <EmptyState title="No findings yet" description="Findings appear once documents are risk-assessed." />
          ) : (
            <ol className="divide-y">
              {top.data.items.map((f) => (
                <li key={f.code} className="flex items-center gap-3 px-4 py-2.5 text-sm">
                  <RiskBadge level={f.severity} />
                  <span className="min-w-0 flex-1 truncate" title={f.title}>
                    {f.title} <span className="text-xs text-muted-foreground">({f.code})</span>
                  </span>
                  <span className="font-medium tabular-nums">{formatNumber(f.count)}</span>
                </li>
              ))}
            </ol>
          )}
        </Card>

        {isAdmin && (
          <PipelineHealthCard health={health} tooltipStyle={tooltipStyle} axisProps={axisProps} series={colors.series} grid={colors.grid} />
        )}
      </div>
    </div>
  );
}

function PipelineHealthCard({
  health,
  tooltipStyle,
  axisProps,
  series,
  grid,
}: {
  health: ReturnType<typeof usePipelineHealth>;
  tooltipStyle: object;
  axisProps: object;
  series: string[];
  grid: string;
}) {
  const h = health.data;
  const rows = (h?.stage_latency ?? []).map((s) => ({ ...s, label: STAGE_LABEL[s.stage] ?? s.stage }));
  return (
    <div className="min-w-0 space-y-3">
      <div className="grid grid-cols-2 gap-3">
        <KpiTile label="Queue depth" value={formatNumber(h?.queue_depth)} loading={health.isPending} />
        <KpiTile label="Failed (24h)" value={formatNumber(h?.failed_24h)} loading={health.isPending} tone={h && h.failed_24h > 0 ? 'danger' : 'default'} />
      </div>
      <ChartCard
        title="Stage latency"
        description="p50 and p95 per pipeline stage"
        loading={health.isPending}
        error={health.error}
        onRetry={() => void health.refetch()}
        isEmpty={rows.length === 0}
        height={220}
        table={{ headers: ['Stage', 'p50', 'p95'], rows: rows.map((r) => [r.label, formatMs(r.p50_ms), formatMs(r.p95_ms)]) }}
      >
        <ResponsiveContainer width="100%" height="100%">
          <BarChart data={rows} margin={{ top: 8, right: 8, left: 0, bottom: 0 }} barGap={2}>
            <CartesianGrid vertical={false} stroke={grid} />
            <XAxis dataKey="label" {...axisProps} />
            <YAxis tickFormatter={(v: number) => formatMs(v)} {...axisProps} width={56} />
            <Tooltip {...tooltipStyle} formatter={(v: number) => formatMs(v)} />
            <Legend wrapperStyle={{ fontSize: 12 }} />
            <Bar dataKey="p50_ms" name="p50" fill={series[0]} radius={[4, 4, 0, 0]} maxBarSize={20} />
            <Bar dataKey="p95_ms" name="p95" fill={series[1]} radius={[4, 4, 0, 0]} maxBarSize={20} />
          </BarChart>
        </ResponsiveContainer>
      </ChartCard>
    </div>
  );
}
