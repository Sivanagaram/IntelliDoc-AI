import type { ReactNode } from 'react';
import type { Role } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';

/** Render children only if the current user has at least `role`. */
export function RequireRole({ role, children, fallback = null }: { role: Role; children: ReactNode; fallback?: ReactNode }) {
  const { can } = useAuth();
  return <>{can(role) ? children : fallback}</>;
}
