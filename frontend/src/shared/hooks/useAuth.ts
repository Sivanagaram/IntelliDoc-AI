import { useQuery, useQueryClient } from '@tanstack/react-query';
import { useCallback } from 'react';
import { api } from '@/shared/api/client';
import { useAuthStore } from '@/shared/api/auth-store';
import type { Role, TokenPair, UserMe } from '@/shared/api/types';
import { hasRole } from '@/shared/lib/roles';

export const ME_KEY = ['auth', 'me'] as const;

/** Current session: the /auth/me profile (when a token exists) plus login/logout helpers. */
export function useAuth() {
  const qc = useQueryClient();
  const accessToken = useAuthStore((s) => s.accessToken);
  const refreshToken = useAuthStore((s) => s.refreshToken);
  const isAuthenticated = Boolean(accessToken || refreshToken);

  const me = useQuery({
    queryKey: ME_KEY,
    queryFn: async () => {
      const u = await api.get<UserMe>('/auth/me');
      useAuthStore.getState().setUser(u);
      return u;
    },
    enabled: isAuthenticated,
    staleTime: 5 * 60_000,
    retry: false,
  });

  const signIn = useCallback(
    async (pair: TokenPair) => {
      useAuthStore.getState().setTokens(pair);
      await qc.invalidateQueries({ queryKey: ME_KEY });
    },
    [qc],
  );

  const signOut = useCallback(async () => {
    const rt = useAuthStore.getState().refreshToken;
    if (rt) {
      try {
        await api.post('/auth/logout', { refresh_token: rt });
      } catch {
        /* best effort */
      }
    }
    useAuthStore.getState().clear();
    qc.clear();
  }, [qc]);

  const user = me.data ?? null;
  const can = useCallback((role: Role) => hasRole(user?.role, role), [user]);

  return { user, isAuthenticated, isLoading: isAuthenticated && me.isPending, error: me.error, signIn, signOut, can };
}
