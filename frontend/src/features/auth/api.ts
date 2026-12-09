import { useMutation } from '@tanstack/react-query';
import { api } from '@/shared/api/client';
import type { AcceptInvitationRequest, LoginRequest, RegisterRequest, TokenPair } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';

export function useLogin() {
  const { signIn } = useAuth();
  return useMutation({
    mutationFn: (body: LoginRequest) => api.post<TokenPair>('/auth/login', body, { auth: false }),
    onSuccess: signIn,
  });
}

export function useRegister() {
  const { signIn } = useAuth();
  return useMutation({
    mutationFn: (body: RegisterRequest) => api.post<TokenPair>('/auth/register', body, { auth: false }),
    onSuccess: signIn,
  });
}

export function useAcceptInvitation() {
  const { signIn } = useAuth();
  return useMutation({
    mutationFn: (body: AcceptInvitationRequest) => api.post<TokenPair>('/auth/invitations/accept', body, { auth: false }),
    onSuccess: signIn,
  });
}
