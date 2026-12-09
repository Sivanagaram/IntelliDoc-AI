import { useQuery } from '@tanstack/react-query';
import { api } from '@/shared/api/client';
import type { SearchRequest, SearchResponse } from '@/shared/api/types';

export function useSearch(req: SearchRequest | null) {
  return useQuery({
    queryKey: ['search', req],
    queryFn: ({ signal }) => api.post<SearchResponse>('/search', req, { signal }),
    enabled: Boolean(req?.query.trim()),
    staleTime: 60_000,
  });
}
