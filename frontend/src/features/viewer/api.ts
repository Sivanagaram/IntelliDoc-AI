import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/shared/api/client';
import type {
  DocumentDetail,
  DocumentFields,
  DocumentText,
  Entity,
  Finding,
  FindingUpdate,
  Job,
  PageInfo,
  PageOCR,
  RiskAssessment,
  SimilarResponse,
  Summary,
} from '@/shared/api/types';

const k = (id: string, ...rest: unknown[]) => ['document', id, ...rest] as const;

export function useDocument(id: string) {
  return useQuery({
    queryKey: k(id),
    queryFn: () => api.get<DocumentDetail>(`/documents/${id}`),
    refetchInterval: (q) => {
      const s = q.state.data?.status;
      return s === 'processing' || s === 'queued' || s === 'uploaded' ? 5000 : false;
    },
  });
}

export function usePages(id: string, enabled = true) {
  return useQuery({ queryKey: k(id, 'pages'), queryFn: () => api.get<PageInfo[]>(`/documents/${id}/pages`), enabled });
}

export function usePageOcr(id: string, page: number, enabled: boolean) {
  return useQuery({ queryKey: k(id, 'ocr', page), queryFn: () => api.get<PageOCR>(`/documents/${id}/pages/${page}/ocr`), enabled, staleTime: 5 * 60_000 });
}

export function useEntities(id: string, piiOnly: boolean, enabled = true) {
  return useQuery({
    queryKey: k(id, 'entities', piiOnly),
    queryFn: () => api.get<Entity[]>(`/documents/${id}/entities`, { query: { pii_only: piiOnly || undefined } }),
    enabled,
  });
}

export function useFields(id: string, enabled = true) {
  return useQuery({ queryKey: k(id, 'fields'), queryFn: () => api.get<DocumentFields>(`/documents/${id}/fields`), enabled });
}

export function useRisk(id: string, enabled = true) {
  return useQuery({ queryKey: k(id, 'risk'), queryFn: () => api.get<RiskAssessment>(`/documents/${id}/risk`), enabled, retry: false });
}

export function useText(id: string, enabled: boolean) {
  return useQuery({ queryKey: k(id, 'text'), queryFn: () => api.get<DocumentText>(`/documents/${id}/text`), enabled });
}

export function useSimilar(id: string, enabled: boolean) {
  return useQuery({ queryKey: k(id, 'similar'), queryFn: () => api.get<SimilarResponse>(`/documents/${id}/similar`, { query: { k: 5 } }), enabled });
}

export function useSummary(id: string, enabled: boolean) {
  return useQuery({
    queryKey: k(id, 'summary'),
    queryFn: () => api.get<Summary>(`/documents/${id}/summary`, { query: { kind: 'executive' } }),
    enabled,
    retry: false,
  });
}

export function useRegenerateSummary(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<Summary>(`/documents/${id}/summary`, { kind: 'executive' }),
    onSuccess: (s) => qc.setQueryData(k(id, 'summary'), s),
  });
}

export function useReprocess(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<Job>(`/documents/${id}/reprocess`, {}, { headers: { 'Idempotency-Key': crypto.randomUUID() } }),
    onSuccess: () => qc.invalidateQueries({ queryKey: k(id) }),
  });
}

export function useUpdateFinding(documentId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: FindingUpdate }) => api.patch<Finding>(`/risk/findings/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: k(documentId, 'risk') }),
  });
}

export function useExplainFinding(documentId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<{ explanation: string }>(`/risk/findings/${id}/explain`),
    onSuccess: (res, id) =>
      qc.setQueryData<RiskAssessment>(k(documentId, 'risk'), (old) =>
        old ? { ...old, findings: old.findings.map((f) => (f.id === id ? { ...f, explanation: res.explanation } : f)) } : old,
      ),
  });
}
