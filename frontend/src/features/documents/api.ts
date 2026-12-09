import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useEffect, useState } from 'react';
import { api } from '@/shared/api/client';
import { openEventStream } from '@/shared/api/sse';
import type {
  DocumentListParams,
  DocumentSummary,
  Job,
  JobDoneEvent,
  JobStatusEvent,
  Page,
  StageRun,
  UploadResponse,
} from '@/shared/api/types';

export const documentsKey = ['documents'] as const;

export function useDocuments(params: DocumentListParams) {
  return useQuery({
    queryKey: [...documentsKey, 'list', params],
    queryFn: ({ signal }) => api.get<Page<DocumentSummary>>('/documents', { query: { ...params }, signal }),
    placeholderData: keepPreviousData,
  });
}

/** Multipart upload: each file appended as `files` (04: `files[]`, 1–20) plus optional csv `tags`. */
export function useUpload() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ files, tags }: { files: File[]; tags?: string }) => {
      const fd = new FormData();
      files.forEach((f) => fd.append('files', f, f.name));
      if (tags?.trim()) fd.append('tags', tags.trim());
      return api.post<UploadResponse>('/documents', fd, { headers: { 'Idempotency-Key': crypto.randomUUID() } });
    },
    onSuccess: () => qc.invalidateQueries({ queryKey: documentsKey }),
  });
}

export function useBulkReprocess() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: string[]) =>
      Promise.allSettled(ids.map((id) => api.post<Job>(`/documents/${id}/reprocess`, {}, { headers: { 'Idempotency-Key': crypto.randomUUID() } }))),
    onSettled: () => qc.invalidateQueries({ queryKey: documentsKey }),
  });
}

export function useBulkDelete() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (ids: string[]) => Promise.allSettled(ids.map((id) => api.delete(`/documents/${id}`))),
    onSettled: () => qc.invalidateQueries({ queryKey: documentsKey }),
  });
}

export interface JobLive {
  stages: Partial<Record<StageRun['stage'], StageRun>>;
  status: Job['status'] | null;
  documentStatus: JobStatusEvent['document_status'] | null;
  done: boolean;
  connectionError: boolean;
  error: string | null;
}

/** Initial GET /jobs/{id}, then live StageRun/status/done events via SSE. */
export function useJobProgress(jobId: string | null | undefined) {
  const qc = useQueryClient();
  const [live, setLive] = useState<JobLive>({ stages: {}, status: null, documentStatus: null, done: false, connectionError: false, error: null });

  const job = useQuery({
    queryKey: ['jobs', jobId],
    queryFn: () => api.get<Job>(`/jobs/${jobId}`),
    enabled: Boolean(jobId),
  });

  useEffect(() => {
    if (!job.data) return;
    const terminal = ['succeeded', 'failed', 'cancelled'].includes(job.data.status);
    setLive((l) => ({
      ...l,
      stages: { ...Object.fromEntries(job.data.stages.map((s) => [s.stage, s])), ...l.stages },
      status: l.status ?? job.data.status,
      done: l.done || terminal,
      error: job.data.error,
    }));
  }, [job.data]);

  const isTerminal = job.data ? ['succeeded', 'failed', 'cancelled'].includes(job.data.status) : false;

  useEffect(() => {
    if (!jobId || isTerminal) return;
    const close = openEventStream<{ stage: StageRun; status: JobStatusEvent; done: JobDoneEvent }>(`/jobs/${jobId}/events`, {
      terminalEvents: ['done'],
      handlers: {
        stage: (s) => setLive((l) => ({ ...l, connectionError: false, stages: { ...l.stages, [s.stage]: s } })),
        status: (s) => setLive((l) => ({ ...l, connectionError: false, status: s.status, documentStatus: s.document_status })),
        done: (d) => {
          setLive((l) => ({ ...l, done: true, documentStatus: d.document_status }));
          void qc.invalidateQueries({ queryKey: ['jobs', jobId] });
          void qc.invalidateQueries({ queryKey: documentsKey });
        },
      },
      onError: (willRetry) => setLive((l) => ({ ...l, connectionError: !willRetry || l.connectionError })),
    });
    return close;
  }, [jobId, isTerminal, qc]);

  return { job, live };
}
