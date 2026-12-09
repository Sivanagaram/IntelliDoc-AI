import type { ReactNode } from 'react';
import { Link, Navigate, Outlet, useLocation } from 'react-router-dom';
import type { Role } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';
import { Button, ErrorState, PageSpinner } from '@/shared/ui';

/** Requires a session; redirects to /login with a return path otherwise. */
export function ProtectedRoute({ children }: { children?: ReactNode }) {
  const { isAuthenticated, isLoading, user, error } = useAuth();
  const location = useLocation();
  if (!isAuthenticated) {
    return <Navigate to="/login" replace state={{ from: location.pathname + location.search }} />;
  }
  if (isLoading) return <PageSpinner />;
  if (!user) return <ErrorState error={error} onRetry={() => window.location.reload()} title="Could not load your profile" />;
  return <>{children ?? <Outlet />}</>;
}

/** Route-level role gate (admin > analyst > reviewer > viewer). */
export function RoleRoute({ role, children }: { role: Role; children?: ReactNode }) {
  const { can } = useAuth();
  if (!can(role)) return <Forbidden role={role} />;
  return <>{children ?? <Outlet />}</>;
}

export function Forbidden({ role }: { role: Role }) {
  return (
    <div className="mx-auto max-w-md py-16 text-center">
      <h1 className="text-xl font-semibold">Access restricted</h1>
      <p className="mt-2 text-sm text-muted-foreground">This page requires the {role} role or higher.</p>
      <Button asChild className="mt-4">
        <Link to="/">Back to dashboard</Link>
      </Button>
    </div>
  );
}

/** Public pages (login/register) bounce signed-in users to the app. */
export function PublicOnlyRoute({ children }: { children?: ReactNode }) {
  const { isAuthenticated } = useAuth();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? '/';
  if (isAuthenticated) return <Navigate to={from} replace />;
  return <>{children ?? <Outlet />}</>;
}
