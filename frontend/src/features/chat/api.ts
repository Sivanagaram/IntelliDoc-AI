import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/shared/api/client';
import { postStream } from '@/shared/api/sse';
import type { ChatMessage, ChatSession, ChatSessionCreate, ChatSessionDetail, ChatStreamError, Citation, DocumentSummary, Page } from '@/shared/api/types';

export const sessionsKey = ['chat', 'sessions'] as const;

export function useSessions() {
  return useQuery({ queryKey: sessionsKey, queryFn: () => api.get<Page<ChatSession>>('/chat/sessions', { query: { limit: 50 } }) });
}

export function useSession(id: string | undefined) {
  return useQuery({ queryKey: ['chat', 'session', id], queryFn: () => api.get<ChatSessionDetail>(`/chat/sessions/${id}`), enabled: Boolean(id) });
}

export function useCreateSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: ChatSessionCreate) => api.post<ChatSession>('/chat/sessions', body),
    onSuccess: () => qc.invalidateQueries({ queryKey: sessionsKey }),
  });
}

export function useDeleteSession() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.delete(`/chat/sessions/${id}`),
    onSuccess: () => qc.invalidateQueries({ queryKey: sessionsKey }),
  });
}

export function useFeedback() {
  return useMutation({ mutationFn: ({ id, value }: { id: string; value: -1 | 1 }) => api.post<void>(`/chat/messages/${id}/feedback`, { value }) });
}

export function useDocumentPicker(q: string, enabled: boolean) {
  return useQuery({
    enabled,
    queryKey: ['documents', 'picker', q],
    queryFn: () => api.get<Page<DocumentSummary>>('/documents', { query: { q: q || undefined, limit: 20, status: 'completed' } }),
  });
}

export interface ChatStreamEvents {
  citations: Citation[];
  token: { delta: string };
  done: ChatMessage;
  error: ChatStreamError;
}

export interface StreamCallbacks {
  onCitations: (c: Citation[]) => void;
  onToken: (delta: string) => void;
  onDone: (m: ChatMessage) => void;
  onError: (e: ChatStreamError) => void;
}

/** POST /chat/sessions/{id}/messages with stream=true and parse the SSE body. */
export function streamMessage(sessionId: string, content: string, cb: StreamCallbacks, signal: AbortSignal): Promise<void> {
  return postStream<ChatStreamEvents>(`/chat/sessions/${sessionId}/messages`, {
    body: { content, stream: true },
    signal,
    handlers: {
      citations: (c) => cb.onCitations(Array.isArray(c) ? c : []),
      token: (t) => cb.onToken(typeof t === 'object' && t ? t.delta : String(t)),
      done: (m) => cb.onDone(m),
      error: (e) => cb.onError(typeof e === 'object' && e ? e : { code: 'STREAM_ERROR', message: String(e) }),
    },
  });
}
