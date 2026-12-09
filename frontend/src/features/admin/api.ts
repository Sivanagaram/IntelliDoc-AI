import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '@/shared/api/client';
import type {
  AuditLog,
  Invitation,
  InvitationCreate,
  Job,
  JobStatus,
  MLModel,
  ModelTask,
  Organization,
  OrganizationUpdate,
  Page,
  Role,
  User,
  UserUpdate,
} from '@/shared/api/types';

export function useUsers(params: { role?: Role; cursor?: string }) {
  return useQuery({
    queryKey: ['admin', 'users', params],
    queryFn: () => api.get<Page<User>>('/users', { query: { ...params, limit: 25 } }),
    placeholderData: keepPreviousData,
  });
}

export function useUpdateUser() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: ({ id, body }: { id: string; body: UserUpdate }) => api.patch<User>(`/users/${id}`, body),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'users'] }),
  });
}

export function useInvite() {
  return useMutation({ mutationFn: (body: InvitationCreate) => api.post<Invitation>('/users/invitations', body) });
}

export function useOrganization() {
  return useQuery({ queryKey: ['organization'], queryFn: () => api.get<Organization>('/organization') });
}

export function useUpdateOrganization() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (body: OrganizationUpdate) => api.patch<Organization>('/organization', body),
    onSuccess: (o) => qc.setQueryData(['organization'], o),
  });
}

export function useModels(task?: ModelTask) {
  return useQuery({ queryKey: ['admin', 'models', task], queryFn: () => api.get<MLModel[]>('/models', { query: { task } }) });
}

export function useActivateModel() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<MLModel>(`/models/${id}/activate`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'models'] }),
  });
}

export interface AuditFilters {
  action?: string;
  actor_id?: string;
  target_id?: string;
  from?: string;
  to?: string;
}

export function useAuditLogs(params: AuditFilters & { cursor?: string }) {
  return useQuery({
    queryKey: ['admin', 'audit', params],
    queryFn: () => api.get<Page<AuditLog>>('/audit-logs', { query: { ...params, limit: 50 } }),
    placeholderData: keepPreviousData,
  });
}

export function useJobs(params: { status?: JobStatus; cursor?: string }) {
  return useQuery({
    queryKey: ['admin', 'jobs', params],
    queryFn: () => api.get<Page<Job>>('/jobs', { query: { ...params, limit: 25 } }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
}

export function useCancelJob() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (id: string) => api.post<Job>(`/jobs/${id}/cancel`),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['admin', 'jobs'] }),
  });
}
