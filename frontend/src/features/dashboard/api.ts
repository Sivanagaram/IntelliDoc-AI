import { useQuery } from '@tanstack/react-query';
import { api } from '@/shared/api/client';
import type { Overview, PipelineHealth, RiskTrend, TopFindings } from '@/shared/api/types';

export interface RangeQuery {
  from?: string;
  to?: string;
}

export function useOverview(range: RangeQuery) {
  return useQuery({ queryKey: ['dashboard', 'overview', range], queryFn: () => api.get<Overview>('/dashboard/overview', { query: { ...range } }) });
}

export function useRiskTrend(range: RangeQuery, bucket: 'day' | 'week' = 'day') {
  return useQuery({
    queryKey: ['dashboard', 'risk-trend', range, bucket],
    queryFn: () => api.get<RiskTrend>('/dashboard/risk-trend', { query: { ...range, bucket } }),
  });
}

export function useTopFindings(limit = 10) {
  return useQuery({ queryKey: ['dashboard', 'top-findings', limit], queryFn: () => api.get<TopFindings>('/dashboard/top-findings', { query: { limit } }) });
}

export function usePipelineHealth(enabled: boolean) {
  return useQuery({
    queryKey: ['dashboard', 'pipeline-health'],
    queryFn: () => api.get<PipelineHealth>('/dashboard/pipeline-health'),
    enabled,
    refetchInterval: enabled ? 30_000 : false,
  });
}
