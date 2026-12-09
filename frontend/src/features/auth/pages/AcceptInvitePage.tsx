import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { z } from 'zod';
import { Button, FormField, Input } from '@/shared/ui';
import { useAcceptInvitation } from '../api';
import { AuthLayout, FormError } from '../components/AuthLayout';
import { passwordSchema } from './RegisterPage';

const schema = z
  .object({
    full_name: z.string().trim().min(1, 'Your name is required'),
    password: passwordSchema,
    confirm: z.string(),
  })
  .refine((v) => v.password === v.confirm, { message: 'Passwords do not match', path: ['confirm'] });
type Values = z.infer<typeof schema>;

export function AcceptInvitePage() {
  const [params] = useSearchParams();
  const token = params.get('token') ?? '';
  const accept = useAcceptInvitation();
  const navigate = useNavigate();
  const { register, handleSubmit, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { full_name: '', password: '', confirm: '' },
  });

  if (!token) {
    return (
      <AuthLayout title="Invalid invitation" subtitle="This link has no invitation token. Ask your admin for a new invitation.">
        <Button asChild className="w-full">
          <Link to="/login">Go to sign in</Link>
        </Button>
      </AuthLayout>
    );
  }

  const onSubmit = handleSubmit(async ({ full_name, password }) => {
    try {
      await accept.mutateAsync({ token, full_name, password });
      navigate('/', { replace: true });
    } catch {
      /* shown via accept.error */
    }
  });

  return (
    <AuthLayout title="Accept invitation" subtitle="Set up your account to join your team.">
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <FormError error={accept.error} />
        <FormField label="Full name" error={formState.errors.full_name?.message}>
          {(p) => <Input {...p} autoComplete="name" {...register('full_name')} />}
        </FormField>
        <FormField label="Password" error={formState.errors.password?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('password')} />}
        </FormField>
        <FormField label="Confirm password" error={formState.errors.confirm?.message}>
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('confirm')} />}
        </FormField>
        <Button type="submit" className="w-full" loading={accept.isPending}>
          Join organisation
        </Button>
      </form>
    </AuthLayout>
  );
}
