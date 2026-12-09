import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { Copy, UserPlus } from 'lucide-react';
import { z } from 'zod';
import { ROLES, type Invitation, type Role, type User } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';
import { useCursorPagination } from '@/shared/hooks/useCursorPagination';
import { formatDateTime, humanize } from '@/shared/lib/format';
import { Badge, Button, DataTable, Dialog, FormField, Input, Label, PageHeader, Select, enumOptions, toast, type Column } from '@/shared/ui';
import { useInvite, useUpdateUser, useUsers } from '../api';

const roleOptions = enumOptions(ROLES, humanize);

export function UsersPage() {
  const [role, setRole] = useState<Role | ''>('');
  const pager = useCursorPagination();
  useEffect(() => pager.reset(), [role]); // eslint-disable-line react-hooks/exhaustive-deps
  const users = useUsers({ role: role || undefined, cursor: pager.cursor });
  const update = useUpdateUser();
  const { user: me } = useAuth();
  const [inviteOpen, setInviteOpen] = useState(false);

  const change = (u: User, body: { role?: Role; is_active?: boolean }) =>
    update.mutate({ id: u.id, body }, { onSuccess: () => toast.success(`Updated ${u.full_name}`), onError: (e) => toast.error(e, 'Update failed') });

  const columns = useMemo<Column<User>[]>(
    () => [
      {
        key: 'name',
        header: 'User',
        cell: (u) => (
          <div>
            <p className="font-medium">
              {u.full_name} {u.id === me?.id && <Badge tone="info">You</Badge>}
            </p>
            <p className="text-xs text-muted-foreground">{u.email}</p>
          </div>
        ),
      },
      {
        key: 'role',
        header: 'Role',
        cell: (u) => (
          <Select
            aria-label={`Role for ${u.full_name}`}
            options={roleOptions}
            value={u.role}
            disabled={u.id === me?.id || update.isPending}
            onChange={(e) => change(u, { role: e.target.value as Role })}
            wrapperClassName="w-32"
          />
        ),
      },
      {
        key: 'active',
        header: 'Active',
        cell: (u) => (
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" role="switch" className="h-4 w-4" checked={u.is_active} disabled={u.id === me?.id || update.isPending} onChange={() => change(u, { is_active: !u.is_active })} aria-label={`${u.full_name} active`} />
            <span className="hidden sm:inline">{u.is_active ? 'Active' : 'Disabled'}</span>
          </label>
        ),
      },
      { key: 'created', header: 'Joined', hideBelow: 'md', cell: (u) => <span className="text-xs">{formatDateTime(u.created_at)}</span> },
      { key: 'login', header: 'Last login', hideBelow: 'lg', cell: (u) => <span className="text-xs">{formatDateTime(u.last_login_at)}</span> },
    ],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [me?.id, update.isPending],
  );

  return (
    <div className="space-y-4">
      <PageHeader
        title="Users"
        description="Manage roles and access for your organisation."
        actions={
          <Button onClick={() => setInviteOpen(true)}>
            <UserPlus className="h-4 w-4" aria-hidden="true" /> Invite user
          </Button>
        }
      />
      <div className="w-48 space-y-1">
        <Label htmlFor="u-role">Role</Label>
        <Select id="u-role" placeholder="All roles" options={roleOptions} value={role} onChange={(e) => setRole(e.target.value as Role | '')} />
      </div>
      <DataTable
        caption="Users"
        columns={columns}
        rows={users.data?.items}
        getRowId={(u) => u.id}
        loading={users.isFetching}
        error={users.error}
        onRetry={() => void users.refetch()}
        pagination={{ page: pager.page, hasPrev: pager.hasPrev, hasNext: Boolean(users.data?.next_cursor), onPrev: pager.prev, onNext: () => pager.next(users.data?.next_cursor), total: users.data?.total }}
      />
      <InviteDialog open={inviteOpen} onOpenChange={setInviteOpen} />
    </div>
  );
}

const inviteSchema = z.object({ email: z.string().email('Enter a valid email'), role: z.enum(ROLES) });
type InviteValues = z.infer<typeof inviteSchema>;

function InviteDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const invite = useInvite();
  const [result, setResult] = useState<Invitation | null>(null);
  const { register, handleSubmit, formState, reset } = useForm<InviteValues>({ resolver: zodResolver(inviteSchema), defaultValues: { email: '', role: 'viewer' } });
  const close = (o: boolean) => {
    onOpenChange(o);
    if (!o) {
      setResult(null);
      reset();
      invite.reset();
    }
  };
  const link = result?.token ? `${window.location.origin}/invite?token=${encodeURIComponent(result.token)}` : null;

  return (
    <Dialog open={open} onOpenChange={close} title="Invite a user" description="They will join your organisation with the chosen role.">
      {result ? (
        <div className="space-y-3 text-sm">
          <p>
            Invitation created for <strong>{result.email}</strong> ({humanize(result.role)}), valid until {formatDateTime(result.expires_at)}.
          </p>
          {link && (
            <div className="space-y-1">
              <Label htmlFor="invite-link">Invitation link</Label>
              <div className="flex gap-2">
                <Input id="invite-link" readOnly value={link} onFocus={(e) => e.target.select()} />
                <Button variant="outline" size="icon" aria-label="Copy link" onClick={() => void navigator.clipboard?.writeText(link).then(() => toast.success('Link copied'))}>
                  <Copy className="h-4 w-4" aria-hidden="true" />
                </Button>
              </div>
            </div>
          )}
          <div className="flex justify-end">
            <Button onClick={() => close(false)}>Done</Button>
          </div>
        </div>
      ) : (
        <form
          className="space-y-3"
          noValidate
          onSubmit={handleSubmit((v) => invite.mutate(v, { onSuccess: setResult, onError: (e) => toast.error(e, 'Invite failed') }))}
        >
          <FormField label="Email" error={formState.errors.email?.message}>
            {(p) => <Input {...p} type="email" {...register('email')} />}
          </FormField>
          <FormField label="Role">{(p) => <Select {...p} options={roleOptions} {...register('role')} />}</FormField>
          <div className="flex justify-end gap-2">
            <Button variant="outline" onClick={() => close(false)}>
              Cancel
            </Button>
            <Button type="submit" loading={invite.isPending}>
              Send invitation
            </Button>
          </div>
        </form>
      )}
    </Dialog>
  );
}
