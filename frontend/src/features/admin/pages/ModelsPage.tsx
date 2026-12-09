import { useState } from 'react';
import { CheckCircle2 } from 'lucide-react';
import { MODEL_TASKS, type MLModel, type ModelTask } from '@/shared/api/types';
import { formatDateTime, humanize } from '@/shared/lib/format';
import { Badge, Button, Card, ConfirmDialog, EmptyState, ErrorState, Label, PageHeader, Select, Skeleton, enumOptions, toast } from '@/shared/ui';
import { useActivateModel, useModels } from '../api';
import { MetricsView } from '../components/MetricsView';


export function ModelsPage() {
  const [task, setTask] = useState<ModelTask | ''>('');
  const models = useModels(task || undefined);
  const activate = useActivateModel();
  const [confirm, setConfirm] = useState<MLModel | null>(null);

  const all = models.data ?? [];
  const known = new Set<string>(MODEL_TASKS);
  const tasks = [...MODEL_TASKS, ...new Set(all.map((m) => m.task).filter((t) => !known.has(t)))];
  const grouped = tasks.map((t) => ({ task: t, items: all.filter((m) => m.task === t) })).filter((g) => g.items.length);

  return (
    <div className="space-y-4">
      <PageHeader title="Model registry" description="Versions, evaluation metrics and the active model per task." />
      <div className="w-48 space-y-1">
        <Label htmlFor="m-task">Task</Label>
        <Select id="m-task" placeholder="All tasks" options={enumOptions(MODEL_TASKS, humanize)} value={task} onChange={(e) => setTask(e.target.value as ModelTask | '')} />
      </div>
      {models.isPending ? (
        <Skeleton className="h-40 w-full" />
      ) : models.error ? (
        <Card>
          <ErrorState error={models.error} onRetry={() => void models.refetch()} />
        </Card>
      ) : grouped.length === 0 ? (
        <Card>
          <EmptyState title="No models registered" description="Training scripts register models here." />
        </Card>
      ) : (
        grouped.map((g) => (
          <section key={g.task} aria-labelledby={`task-${g.task}`} className="space-y-2">
            <h2 id={`task-${g.task}`} className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">
              {humanize(g.task)}
            </h2>
            <ul className="grid gap-3 md:grid-cols-2">
              {g.items.map((m) => (
                <li key={m.id} className="min-w-0">
                  <Card className="min-w-0 space-y-2 p-4">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-medium">{m.name}</span>
                      <Badge>v{m.version}</Badge>
                      <Badge>{m.framework}</Badge>
                      {m.is_active && (
                        <Badge tone="success">
                          <CheckCircle2 className="h-3 w-3" aria-hidden="true" /> Active
                        </Badge>
                      )}
                    </div>
                    <MetricsView metrics={m.metrics} />
                    <p className="text-xs text-muted-foreground">
                      Registered {formatDateTime(m.created_at)}
                      {m.activated_at && ` · activated ${formatDateTime(m.activated_at)}`}
                    </p>
                    {!m.is_active && (
                      <Button size="sm" variant="outline" onClick={() => setConfirm(m)}>
                        Activate
                      </Button>
                    )}
                  </Card>
                </li>
              ))}
            </ul>
          </section>
        ))
      )}
      <ConfirmDialog
        open={Boolean(confirm)}
        onOpenChange={(o) => !o && setConfirm(null)}
        title={`Activate ${confirm?.name} v${confirm?.version}?`}
        description="The pipeline will use this model for new runs. Reprocess documents to apply it to existing ones."
        confirmLabel="Activate"
        loading={activate.isPending}
        onConfirm={() =>
          confirm &&
          activate.mutate(confirm.id, {
            onSuccess: () => {
              toast.success('Model activated');
              setConfirm(null);
            },
            onError: (e) => toast.error(e, 'Activation failed'),
          })
        }
      />
    </div>
  );
}
