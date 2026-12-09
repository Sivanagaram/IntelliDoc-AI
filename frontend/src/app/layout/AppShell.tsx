import { useState } from 'react';
import { NavLink, Outlet, useLocation } from 'react-router-dom';
import * as DM from '@radix-ui/react-dropdown-menu';
import { FileSearch, LogOut, Menu, Moon, Sun, UserCircle } from 'lucide-react';
import { NAV } from '@/app/nav.config';
import { useAuth } from '@/shared/hooks/useAuth';
import { useTheme } from '@/shared/hooks/useTheme';
import { cn } from '@/shared/lib/cn';
import { humanize } from '@/shared/lib/format';
import { Button, Sheet } from '@/shared/ui';
import { ErrorBoundary } from './ErrorBoundary';

function NavList({ onNavigate }: { onNavigate?: () => void }) {
  const { can } = useAuth();
  return (
    <nav aria-label="Main" className="space-y-5">
      {NAV.map((group) => {
        const items = group.items.filter((i) => can(i.role));
        if (!items.length) return null;
        return (
          <div key={group.label}>
            <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wide text-muted-foreground">{group.label}</p>
            <ul className="space-y-0.5">
              {items.map((item) => (
                <li key={item.to}>
                  <NavLink
                    to={item.to}
                    end={item.end}
                    onClick={onNavigate}
                    className={({ isActive }) =>
                      cn(
                        'flex items-center gap-3 rounded-md px-3 py-2 text-sm hover:bg-accent',
                        isActive ? 'bg-accent font-medium text-foreground' : 'text-muted-foreground',
                      )
                    }
                  >
                    <item.icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    {item.label}
                  </NavLink>
                </li>
              ))}
            </ul>
          </div>
        );
      })}
    </nav>
  );
}

function Brand() {
  return (
    <div className="flex items-center gap-2 px-3 font-semibold">
      <FileSearch className="h-5 w-5 text-primary" aria-hidden="true" />
      IntelliDoc AI
    </div>
  );
}

function UserMenu() {
  const { user, signOut } = useAuth();
  return (
    <DM.Root>
      <DM.Trigger asChild>
        <Button variant="ghost" size="sm" aria-label="User menu">
          <UserCircle className="h-5 w-5" aria-hidden="true" />
          <span className="hidden max-w-[10rem] truncate sm:inline">{user?.full_name ?? 'Account'}</span>
        </Button>
      </DM.Trigger>
      <DM.Portal>
        <DM.Content align="end" sideOffset={6} className="z-50 min-w-[14rem] rounded-md border bg-card p-1 text-sm shadow-md">
          {user && (
            <div className="px-2 py-1.5">
              <p className="font-medium">{user.full_name}</p>
              <p className="truncate text-xs text-muted-foreground">{user.email}</p>
              <p className="mt-1 text-xs text-muted-foreground">
                {humanize(user.role)} · {user.org.name}
              </p>
            </div>
          )}
          <DM.Separator className="my-1 h-px bg-border" />
          <DM.Item
            onSelect={() => void signOut()}
            className="flex cursor-pointer items-center gap-2 rounded px-2 py-1.5 outline-none data-[highlighted]:bg-accent"
          >
            <LogOut className="h-4 w-4" aria-hidden="true" /> Sign out
          </DM.Item>
        </DM.Content>
      </DM.Portal>
    </DM.Root>
  );
}

export function AppShell() {
  const [drawer, setDrawer] = useState(false);
  const { theme, toggle } = useTheme();
  const location = useLocation();

  return (
    <div className="flex min-h-screen">
      <a href="#main" className="sr-only focus:not-sr-only focus:fixed focus:left-2 focus:top-2 focus:z-50 focus:rounded focus:bg-card focus:p-2">
        Skip to content
      </a>
      {/* Outer column stretches with the page (full-height background/border); inner part sticks. */}
      <aside className="hidden w-60 shrink-0 border-r bg-card md:block">
        <div className="sticky top-0 flex h-screen flex-col gap-6 overflow-y-auto py-4">
          <Brand />
          <div className="px-2">
            <NavList />
          </div>
        </div>
      </aside>
      <Sheet open={drawer} onOpenChange={setDrawer} side="left" title="Navigation">
        <NavList onNavigate={() => setDrawer(false)} />
      </Sheet>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center gap-2 border-b bg-background/95 px-3 backdrop-blur sm:px-4">
          <Button variant="ghost" size="icon" className="md:hidden" aria-label="Open navigation" onClick={() => setDrawer(true)}>
            <Menu className="h-5 w-5" aria-hidden="true" />
          </Button>
          <div className="md:hidden">
            <Brand />
          </div>
          <div className="ml-auto flex items-center gap-1">
            <Button variant="ghost" size="icon" onClick={toggle} aria-label={theme === 'dark' ? 'Switch to light mode' : 'Switch to dark mode'}>
              {theme === 'dark' ? <Sun className="h-5 w-5" aria-hidden="true" /> : <Moon className="h-5 w-5" aria-hidden="true" />}
            </Button>
            <UserMenu />
          </div>
        </header>
        <main id="main" className="min-w-0 flex-1 p-4 sm:p-6" tabIndex={-1}>
          <ErrorBoundary resetKey={location.pathname}>
            <Outlet />
          </ErrorBoundary>
        </main>
      </div>
    </div>
  );
}
