import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/shared/api/client';
import type {
  Classification,
  DocType,
  DocumentDetail,
  DocumentFields,
  Entity,
  EntityCreate,
  Field,
  FieldValue,
  Page,
  PageInfo,
  ReviewItem,
  ReviewReason,
} from '@/shared/api/types';

const dk = (id: string, ...rest: unknown[]) => ['document', id, ...rest] as const;

export function useReviewQueue(params: { reason?: ReviewReason; cursor?: string; limit?: number }) {
  return useQuery({
    queryKey: ['review', 'queue', params],
    queryFn: () => api.get<Page<ReviewItem>>('/review/queue', { query: { ...params } }),
    placeholderData: keepPreviousData,
  });
}

export function useReviewDocument(id: string) {
  return useQuery({ queryKey: dk(id), queryFn: () => api.get<DocumentDetail>(`/documents/${id}`) });
}

export function useReviewPages(id: string) {
  return useQuery({ queryKey: dk(id, 'pages'), queryFn: () => api.get<PageInfo[]>(`/documents/${id}/pages`) });
}

export function useClassification(id: string) {
  return useQuery({ queryKey: dk(id, 'classification'), queryFn: () => api.get<Classification>(`/documents/${id}/classification`), retry: false });
}

export function useReviewFields(id: string) {
  return useQuery({ queryKey: dk(id, 'fields'), queryFn: () => api.get<DocumentFields>(`/documents/${id}/fields`) });
}

export function useReviewEntities(id: string) {
  return useQuery({ queryKey: dk(id, 'entities', false), queryFn: () => api.get<Entity[]>(`/documents/${id}/entities`) });
}

export function useReclassify(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (doc_type: DocType) => api.put<Classification>(`/documents/${id}/classification`, { doc_type }),
    onSuccess: (c) => {
      qc.setQueryData(dk(id, 'classification'), c);
      // Manual class triggers extract→summarize; fields will change.
      void qc.invalidateQueries({ queryKey: dk(id) });
    },
  });
}

export function useUpdateField(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ key, value }: { key: string; value: FieldValue }) => api.patch<Field>(`/documents/${id}/fields/${encodeURIComponent(key)}`, { value }),
    onSuccess: (field) =>
      qc.setQueryData<DocumentFields>(dk(id, 'fields'), (old) => {
        if (!old) return old;
        const exists = old.fields.some((f) => f.key === field.key);
        return { ...old, fields: exists ? old.fields.map((f) => (f.key === field.key ? field : f)) : [...old.fields, field] };
      }),
  });
}

export function useAddEntity(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: EntityCreate) => api.post<Entity>(`/documents/${id}/entities`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: dk(id, 'entities') }),
  });
}

export function useDeleteEntity(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (entityId: string) => api.delete(`/documents/${id}/entities/${entityId}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: dk(id, 'entities') }),
  });
}

export function useCompleteReview(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => api.post<DocumentDetail>(`/documents/${id}/review/complete`),
    onSuccess: (d) => {
      qc.setQueryData(dk(id), d);
      void qc.invalidateQueries({ queryKey: ['review', 'queue'] });
      void qc.invalidateQueries({ queryKey: ['documents'] });
    },
  });
}
