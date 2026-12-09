import { zodResolver } from '@hookform/resolvers/zod';
import { useForm } from 'react-hook-form';
import { Link, useNavigate } from 'react-router-dom';
import { z } from 'zod';
import { Button, FormField, Input } from '@/shared/ui';
import { useRegister } from '../api';
import { AuthLayout, FormError } from '../components/AuthLayout';

export const passwordSchema = z.string().min(8, 'Use at least 8 characters').max(128, 'Too long');

const schema = z.object({
  org_name: z.string().trim().min(2, 'Organisation name is required'),
  full_name: z.string().trim().min(1, 'Your name is required'),
  email: z.string().min(1, 'Email is required').email('Enter a valid email'),
  password: passwordSchema,
});
type Values = z.infer<typeof schema>;

export function RegisterPage() {
  const reg = useRegister();
  const navigate = useNavigate();
  const { register, handleSubmit, formState } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { org_name: '', full_name: '', email: '', password: '' },
  });

  const onSubmit = handleSubmit(async (v) => {
    try {
      await reg.mutateAsync(v);
      navigate('/', { replace: true });
    } catch {
      /* shown via reg.error */
    }
  });

  return (
    <AuthLayout
      title="Create your organisation"
      subtitle="You will be the organisation's admin."
      footer={
        <>
          Already have an account?{' '}
          <Link to="/login" className="font-medium text-primary underline-offset-4 hover:underline">
            Sign in
          </Link>
        </>
      }
    >
      <form onSubmit={onSubmit} className="space-y-4" noValidate>
        <FormError error={reg.error} />
        <FormField label="Organisation name" error={formState.errors.org_name?.message}>
          {(p) => <Input {...p} autoComplete="organization" {...register('org_name')} />}
        </FormField>
        <FormField label="Full name" error={formState.errors.full_name?.message}>
          {(p) => <Input {...p} autoComplete="name" {...register('full_name')} />}
        </FormField>
        <FormField label="Work email" error={formState.errors.email?.message}>
          {(p) => <Input {...p} type="email" autoComplete="email" {...register('email')} />}
        </FormField>
        <FormField label="Password" error={formState.errors.password?.message} hint="At least 8 characters.">
          {(p) => <Input {...p} type="password" autoComplete="new-password" {...register('password')} />}
        </FormField>
        <Button type="submit" className="w-full" loading={reg.isPending}>
          Create organisation
        </Button>
      </form>
    </AuthLayout>
  );
}
