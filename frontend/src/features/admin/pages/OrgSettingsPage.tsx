import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';
import { Button, Card, ErrorState, FormField, Input, PageHeader, PageSpinner, Select, toast } from '@/shared/ui';
import { useOrganization, useUpdateOrganization } from '../api';

const schema = z.object({
  name: z.string().trim().min(1, 'Name is required'),
  llm_provider: z.enum(['gemini', 'openai']),
  redact_pii: z.boolean(),
  review_threshold: z.coerce.number().min(0, 'Between 0 and 1').max(1, 'Between 0 and 1'),
  retention_days: z.coerce.number().int('Whole days').min(1, 'At least 1 day').max(3650, 'At most 3650 days'),
});
type Values = z.infer<typeof schema>;

export function OrgSettingsPage() {
  const org = useOrganization();
  const save = useUpdateOrganization();
  const { register, handleSubmit, reset, formState } = useForm<Values>({ resolver: zodResolver(schema) });

  useEffect(() => {
    if (org.data) reset({ name: org.data.name, ...org.data.settings });
  }, [org.data, reset]);

  if (org.isPending) return <PageSpinner />;
  if (org.error) return <ErrorState error={org.error} onRetry={() => void org.refetch()} />;

  const onSubmit = handleSubmit(({ name, ...settings }) =>
    save.mutate({ name, settings }, { onSuccess: () => toast.success('Settings saved'), onError: (e) => toast.error(e, 'Save failed') }),
  );
  const e = formState.errors;

  return (
    <div className="max-w-2xl space-y-4">
      <PageHeader title="Organisation settings" description={`Slug: ${org.data.slug}`} />
      <Card className="p-4">
        <form onSubmit={onSubmit} className="space-y-4" noValidate>
          <FormField label="Organisation name" error={e.name?.message}>
            {(p) => <Input {...p} {...register('name')} />}
          </FormField>
          <FormField label="LLM provider" hint="Used for summaries, chat and explanations. Without an API key the extractive fallback is used.">
            {(p) => (
              <Select
                {...p}
                options={[
                  { value: 'gemini', label: 'Google Gemini' },
                  { value: 'openai', label: 'OpenAI' },
                ]}
                {...register('llm_provider')}
              />
            )}
          </FormField>
          <label className="flex items-start gap-3 text-sm">
            <input type="checkbox" className="mt-0.5 h-4 w-4" {...register('redact_pii')} />
            <span>
              <span className="font-medium">Redact PII before LLM calls</span>
              <span className="block text-xs text-muted-foreground">Names, IDs, account numbers and similar are masked in prompts.</span>
            </span>
          </label>
          <FormField label="Review threshold" error={e.review_threshold?.message} hint="Documents classified below this confidence (0–1) go to review.">
            {(p) => <Input {...p} type="number" step="0.01" min="0" max="1" {...register('review_threshold')} />}
          </FormField>
          <FormField label="Retention (days)" error={e.retention_days?.message}>
            {(p) => <Input {...p} type="number" min="1" step="1" {...register('retention_days')} />}
          </FormField>
          <div className="flex justify-end gap-2">
            <Button variant="outline" disabled={!formState.isDirty} onClick={() => reset()}>
              Reset
            </Button>
            <Button type="submit" loading={save.isPending} disabled={!formState.isDirty}>
              Save changes
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
