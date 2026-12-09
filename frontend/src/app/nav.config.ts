import type { LucideIcon } from 'lucide-react';
import {
  Activity,
  ClipboardCheck,
  FileText,
  LayoutDashboard,
  ListChecks,
  MessageSquare,
  ScrollText,
  Search,
  Settings,
  ShieldAlert,
  SlidersHorizontal,
  Boxes,
  Users,
} from 'lucide-react';
import type { Role } from '@/shared/api/types';

export interface NavItem {
  to: string;
  label: string;
  icon: LucideIcon;
  role: Role;
  end?: boolean;
}

export interface NavGroup {
  label: string;
  items: NavItem[];
}

export const NAV: NavGroup[] = [
  {
    label: 'Workspace',
    items: [
      { to: '/', label: 'Dashboard', icon: LayoutDashboard, role: 'viewer', end: true },
      { to: '/documents', label: 'Documents', icon: FileText, role: 'viewer' },
      { to: '/review', label: 'Review', icon: ClipboardCheck, role: 'reviewer' },
      { to: '/risk', label: 'Risk findings', icon: ShieldAlert, role: 'viewer', end: true },
      { to: '/risk/rules', label: 'Risk rules', icon: ListChecks, role: 'analyst' },
      { to: '/search', label: 'Search', icon: Search, role: 'viewer' },
      { to: '/chat', label: 'Chat', icon: MessageSquare, role: 'viewer' },
    ],
  },
  {
    label: 'Admin',
    items: [
      { to: '/admin/users', label: 'Users', icon: Users, role: 'admin' },
      { to: '/admin/settings', label: 'Organization', icon: Settings, role: 'admin' },
      { to: '/admin/models', label: 'Models', icon: Boxes, role: 'admin' },
      { to: '/admin/jobs', label: 'Job queue', icon: Activity, role: 'admin' },
      { to: '/admin/audit', label: 'Audit log', icon: ScrollText, role: 'admin' },
    ],
  },
];

export const SETTINGS_ICON = SlidersHorizontal;
