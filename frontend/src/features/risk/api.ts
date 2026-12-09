import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/shared/api/client';
import type {
  DocType,
  DocumentSummary,
  Finding,
  FindingStatus,
  FindingUpdate,
  FindingWithDoc,
  Page,
  RiskAssessment,
  RiskLevel,
  RiskRule,
  RiskRuleCreate,
  RuleTestResponse,
  RuleValidateResponse,
} from '@/shared/api/types';

export interface FindingFilters {
  status?: FindingStatus;
  severity?: RiskLevel;
  category?: string;
  doc_type?: DocType;
  document_id?: string;
}

export function findingDocumentId(f: FindingWithDoc): string | undefined {
  return f.document?.id ?? f.document_id;
}

export function useFindings(filters: FindingFilters & { cursor?: string; limit?: number }) {
  return useQuery({
    queryKey: ['risk', 'findings', filters],
    queryFn: () => api.get<Page<FindingWithDoc>>('/risk/findings', { query: { ...filters } }),
    placeholderData: keepPreviousData,
  });
}

/** 04 has no GET /risk/findings/{id}; the detail page loads the document's assessment instead. */
export function useDocumentRisk(documentId: string | null) {
  return useQuery({
    queryKey: ['document', documentId, 'risk'],
    queryFn: () => api.get<RiskAssessment>(`/documents/${documentId}/risk`),
    enabled: Boolean(documentId),
  });
}

export function useUpdateFindings() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ ids, body }: { ids: string[]; body: FindingUpdate }) =>
      Promise.allSettled(ids.map((id) => api.patch<Finding>(`/risk/findings/${id}`, body))),
    onSettled: () => {
      void qc.invalidateQueries({ queryKey: ['risk', 'findings'] });
      void qc.invalidateQueries({ queryKey: ['document'] });
    },
  });
}

export function useExplain() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<{ explanation: string }>(`/risk/findings/${id}/explain`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['document'] }),
  });
}

export function useRules(filters: { category?: string; enabled?: boolean }) {
  return useQuery({ queryKey: ['risk', 'rules', filters], queryFn: () => api.get<RiskRule[]>('/risk/rules', { query: { ...filters } }) });
}

export function useSaveRule() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id?: string; body: Partial<RiskRuleCreate> }) =>
      id ? api.patch<RiskRule>(`/risk/rules/${id}`, body) : api.post<RiskRule>('/risk/rules', body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['risk', 'rules'] }),
  });
}

export function useValidateRule() {
  return useMutation({ mutationFn: (definition: unknown) => api.post<RuleValidateResponse>('/risk/rules/validate', { definition }) });
}

export function useTestRule() {
  return useMutation({
    mutationFn: ({ id, document_id }: { id: string; document_id: string }) => api.post<RuleTestResponse>(`/risk/rules/${id}/test`, { document_id }),
  });
}

export function useDocumentOptions(q: string) {
  return useQuery({
    queryKey: ['documents', 'options', q],
    queryFn: () => api.get<Page<DocumentSummary>>('/documents', { query: { q: q || undefined, limit: 20, sort: 'created_at:desc' } }),
  });
}
