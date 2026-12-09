import { lazy, Suspense, type ComponentType, type ReactNode } from 'react';
import { createBrowserRouter, Navigate, type RouteObject } from 'react-router-dom';
import { PageSpinner } from '@/shared/ui';
import { AppShell } from './layout/AppShell';
import { NotFound } from './layout/NotFound';
import { ProtectedRoute, PublicOnlyRoute, RoleRoute } from './layout/ProtectedRoute';

function lazyPage<M extends Record<string, unknown>>(load: () => Promise<M>, name: keyof M & string) {
  const C = lazy(async () => ({ default: (await load())[name] as ComponentType }));
  return (
    <Suspense fallback={<PageSpinner />}>
      <C />
    </Suspense>
  );
}

const auth = () => import('@/features/auth');
const dashboard = () => import('@/features/dashboard');
const documents = () => import('@/features/documents');
const viewer = () => import('@/features/viewer');
const review = () => import('@/features/review');
const risk = () => import('@/features/risk');
const search = () => import('@/features/search');
const chat = () => import('@/features/chat');
const admin = () => import('@/features/admin');

const role = (r: 'admin' | 'analyst' | 'reviewer' | 'viewer', el: ReactNode) => <RoleRoute role={r}>{el}</RoleRoute>;

export const routes: RouteObject[] = [
  {
    element: <PublicOnlyRoute />,
    children: [
      { path: '/login', element: lazyPage(auth, 'LoginPage') },
      { path: '/register', element: lazyPage(auth, 'RegisterPage') },
    ],
  },
  { path: '/invite', element: lazyPage(auth, 'AcceptInvitePage') },
  {
    element: (
      <ProtectedRoute>
        <AppShell />
      </ProtectedRoute>
    ),
    children: [
      { index: true, element: lazyPage(dashboard, 'DashboardPage') },
      { path: 'documents', element: lazyPage(documents, 'DocumentsPage') },
      { path: 'documents/:id', element: lazyPage(viewer, 'ViewerPage') },
      { path: 'review', element: role('reviewer', lazyPage(review, 'ReviewQueuePage')) },
      { path: 'review/:id', element: role('reviewer', lazyPage(review, 'ReviewDocumentPage')) },
      { path: 'risk', element: lazyPage(risk, 'FindingsPage') },
      { path: 'risk/findings/:id', element: lazyPage(risk, 'FindingDetailPage') },
      { path: 'risk/rules', element: role('analyst', lazyPage(risk, 'RulesPage')) },
      { path: 'search', element: lazyPage(search, 'SearchPage') },
      // One optional-segment route so /chat → /chat/:id (first message) does not remount
      // ChatPage and abort the in-flight answer stream.
      { path: 'chat/:sessionId?', element: lazyPage(chat, 'ChatPage') },
      { path: 'admin', element: <Navigate to="/admin/users" replace /> },
      { path: 'admin/users', element: role('admin', lazyPage(admin, 'UsersPage')) },
      { path: 'admin/settings', element: role('admin', lazyPage(admin, 'OrgSettingsPage')) },
      { path: 'admin/models', element: role('admin', lazyPage(admin, 'ModelsPage')) },
      { path: 'admin/audit', element: role('admin', lazyPage(admin, 'AuditLogPage')) },
      { path: 'admin/jobs', element: role('admin', lazyPage(admin, 'JobsPage')) },
      { path: '*', element: <NotFound /> },
    ],
  },
];

export function createRouter() {
  return createBrowserRouter(routes, { future: { v7_relativeSplatPath: true } });
}
