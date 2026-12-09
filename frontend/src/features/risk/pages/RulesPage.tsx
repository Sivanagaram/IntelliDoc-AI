import { useState } from 'react';
import { Link } from 'react-router-dom';
import { ArrowLeft, FlaskConical, Pencil, Plus, ShieldCheck } from 'lucide-react';
import { DOC_TYPES, RISK_CATEGORIES, RISK_LEVELS, type DocType, type RiskLevel, type RiskRule, type RiskRuleCreate, type RuleTestResponse, type RuleValidateResponse } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';
import { useDebounce } from '@/shared/hooks/useDebounce';
import { docTypeLabel, humanize, riskLabel } from '@/shared/lib/format';
import { viewerLink } from '@/shared/lib/links';
import {
  Badge,
  Button,
  Card,
  Dialog,
  EmptyState,
  ErrorState,
  FormField,
  Input,
  Label,
  PageHeader,
  RiskBadge,
  Select,
  Skeleton,
  Textarea,
  enumOptions,
  toast,
} from '@/shared/ui';
import { useDocumentOptions, useRules, useSaveRule, useTestRule, useValidateRule } from '../api';

type Draft = RiskRuleCreate & { id?: string; definitionText: string };

const EMPTY: Draft = {
  code: '',
  name: '',
  description: '',
  category: 'fraud',
  applies_to: [],
  severity: 'medium',
  weight: 1,
  definition: {},
  is_enabled: true,
  definitionText: '{\n  \n}',
};

function toDraft(r: RiskRule): Draft {
  const { id, org_id: _org, ...rest } = r;
  return { ...rest, id, definitionText: JSON.stringify(r.definition, null, 2) };
}

export function RulesPage() {
  const { can } = useAuth();
  const isAdmin = can('admin');
  const [category, setCategory] = useState('');
  const [enabled, setEnabled] = useState('');
  const rules = useRules({ category: category || undefined, enabled: enabled === '' ? undefined : enabled === 'true' });
  const save = useSaveRule();
  const [draft, setDraft] = useState<Draft | null>(null);

  const toggle = (r: RiskRule) =>
    save.mutate(
      { id: r.id, body: { is_enabled: !r.is_enabled } },
      { onSuccess: () => toast.success(`${r.name} ${r.is_enabled ? 'disabled' : 'enabled'}`), onError: (e) => toast.error(e, 'Update failed') },
    );

  return (
    <div className="space-y-4">
      <Link to="/risk" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Findings
      </Link>
      <PageHeader
        title="Risk rules"
        description="Global rules and your organisation's overrides."
        actions={
          isAdmin && (
            <Button onClick={() => setDraft({ ...EMPTY })}>
              <Plus className="h-4 w-4" aria-hidden="true" /> New rule
            </Button>
          )
        }
      />
      <div className="flex flex-wrap gap-3">
        <div className="w-48 space-y-1">
          <Label htmlFor="r-cat">Category</Label>
          <Select id="r-cat" placeholder="All" options={enumOptions(RISK_CATEGORIES, humanize)} value={category} onChange={(e) => setCategory(e.target.value)} />
        </div>
        <div className="w-40 space-y-1">
          <Label htmlFor="r-en">State</Label>
          <Select
            id="r-en"
            placeholder="All"
            options={[
              { value: 'true', label: 'Enabled' },
              { value: 'false', label: 'Disabled' },
            ]}
            value={enabled}
            onChange={(e) => setEnabled(e.target.value)}
          />
        </div>
      </div>

      {rules.isPending ? (
        <div className="space-y-2">
          {Array.from({ length: 4 }).map((_, i) => (
            <Skeleton key={i} className="h-20 w-full" />
          ))}
        </div>
      ) : rules.error ? (
        <Card>
          <ErrorState error={rules.error} onRetry={() => void rules.refetch()} />
        </Card>
      ) : rules.data.length === 0 ? (
        <Card>
          <EmptyState title="No rules" />
        </Card>
      ) : (
        <ul className="grid gap-3 md:grid-cols-2">
          {rules.data.map((r) => (
            <li key={r.id}>
              <Card className="flex h-full flex-col gap-2 p-4">
                <div className="flex flex-wrap items-center gap-2">
                  <RiskBadge level={r.severity} />
                  <Badge>{humanize(r.category)}</Badge>
                  <Badge tone={r.org_id ? 'info' : 'neutral'}>{r.org_id ? 'Organisation' : 'Global'}</Badge>
                  <span className="text-xs text-muted-foreground">{r.code}</span>
                </div>
                <h2 className="font-medium">{r.name}</h2>
                <p className="flex-1 text-sm text-muted-foreground">{r.description}</p>
                <p className="text-xs text-muted-foreground">
                  Applies to: {r.applies_to.length ? r.applies_to.map(docTypeLabel).join(', ') : 'all types'} · weight {r.weight}
                </p>
                <div className="flex flex-wrap items-center gap-2">
                  <label className="flex items-center gap-2 text-sm">
                    <input type="checkbox" role="switch" className="h-4 w-4" checked={r.is_enabled} disabled={!isAdmin || save.isPending} onChange={() => toggle(r)} aria-label={`${r.name} enabled`} />
                    {r.is_enabled ? 'Enabled' : 'Disabled'}
                  </label>
                  {isAdmin && (
                    <Button size="sm" variant="outline" className="ml-auto" onClick={() => setDraft(toDraft(r))}>
                      <Pencil className="h-4 w-4" aria-hidden="true" /> Edit
                    </Button>
                  )}
                </div>
              </Card>
            </li>
          ))}
        </ul>
      )}

      {draft && <RuleEditor draft={draft} onClose={() => setDraft(null)} />}
    </div>
  );
}

function parseJson(text: string): { value?: Record<string, unknown>; error?: string } {
  try {
    const v: unknown = JSON.parse(text);
    if (typeof v !== 'object' || v === null || Array.isArray(v)) return { error: 'Definition must be a JSON object' };
    return { value: v as Record<string, unknown> };
  } catch (e) {
    return { error: e instanceof Error ? e.message : 'Invalid JSON' };
  }
}

function RuleEditor({ draft: initial, onClose }: { draft: Draft; onClose: () => void }) {
  const [d, setD] = useState<Draft>(initial);
  const [validation, setValidation] = useState<RuleValidateResponse | null>(null);
  const [testResult, setTestResult] = useState<RuleTestResponse | null>(null);
  const [docQ, setDocQ] = useState('');
  const [docId, setDocId] = useState('');
  const docs = useDocumentOptions(useDebounce(docQ, 300));
  const save = useSaveRule();
  const validate = useValidateRule();
  const test = useTestRule();
  const parsed = parseJson(d.definitionText);

  const onValidate = () => {
    if (!parsed.value) return;
    validate.mutate(parsed.value, { onSuccess: setValidation, onError: (e) => toast.error(e, 'Validate failed') });
  };
  const onTest = () => {
    if (!d.id || !docId) return;
    test.mutate({ id: d.id, document_id: docId }, { onSuccess: setTestResult, onError: (e) => toast.error(e, 'Test failed') });
  };
  const onSave = () => {
    if (!parsed.value) return;
    const { id, definitionText: _t, ...rest } = d;
    save.mutate(
      { id, body: { ...rest, definition: parsed.value } },
      {
        onSuccess: () => {
          toast.success('Rule saved');
          onClose();
        },
        onError: (e) => toast.error(e, 'Save failed'),
      },
    );
  };

  return (
    <Dialog
      open
      onOpenChange={(o) => !o && onClose()}
      title={d.id ? `Edit ${d.name}` : 'New rule'}
      className="max-w-3xl"
      footer={
        <>
          <Button variant="outline" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={onSave} loading={save.isPending} disabled={!parsed.value || !d.code || !d.name}>
            Save rule
          </Button>
        </>
      }
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <FormField label="Code">{(p) => <Input {...p} value={d.code} disabled={Boolean(d.id)} onChange={(e) => setD({ ...d, code: e.target.value })} />}</FormField>
        <FormField label="Name">{(p) => <Input {...p} value={d.name} onChange={(e) => setD({ ...d, name: e.target.value })} />}</FormField>
        <FormField label="Description" className="sm:col-span-2">
          {(p) => <Textarea {...p} rows={2} value={d.description} onChange={(e) => setD({ ...d, description: e.target.value })} />}
        </FormField>
        <FormField label="Category">{(p) => <Select {...p} options={enumOptions(RISK_CATEGORIES, humanize)} value={d.category} onChange={(e) => setD({ ...d, category: e.target.value })} />}</FormField>
        <FormField label="Severity">
          {(p) => <Select {...p} options={enumOptions(RISK_LEVELS, riskLabel)} value={d.severity} onChange={(e) => setD({ ...d, severity: e.target.value as RiskLevel })} />}
        </FormField>
        <FormField label="Weight">
          {(p) => <Input {...p} type="number" step="0.1" min="0" value={d.weight} onChange={(e) => setD({ ...d, weight: Number(e.target.value) })} />}
        </FormField>
        <fieldset className="space-y-1">
          <legend className="text-sm font-medium">Applies to (none = all)</legend>
          <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
            {DOC_TYPES.map((t) => (
              <label key={t} className="flex items-center gap-1">
                <input
                  type="checkbox"
                  checked={d.applies_to.includes(t)}
                  onChange={(e) => setD({ ...d, applies_to: e.target.checked ? [...d.applies_to, t] : d.applies_to.filter((x: DocType) => x !== t) })}
                />
                {docTypeLabel(t)}
              </label>
            ))}
          </div>
        </fieldset>
        <FormField label="Definition (JSON)" className="sm:col-span-2" error={parsed.error}>
          {(p) => (
            <Textarea
              {...p}
              rows={12}
              spellCheck={false}
              className="font-mono text-xs"
              value={d.definitionText}
              onChange={(e) => {
                setD({ ...d, definitionText: e.target.value });
                setValidation(null);
              }}
            />
          )}
        </FormField>
      </div>

      <div className="mt-3 flex flex-wrap items-center gap-2">
        <Button size="sm" variant="outline" onClick={onValidate} loading={validate.isPending} disabled={!parsed.value}>
          <ShieldCheck className="h-4 w-4" aria-hidden="true" /> Validate
        </Button>
        {validation && (
          <span role="status" className={validation.valid ? 'text-sm text-green-700 dark:text-green-400' : 'text-sm text-destructive'}>
            {validation.valid ? 'Definition is valid' : `${validation.errors.length} error(s)`}
          </span>
        )}
      </div>
      {validation && !validation.valid && (
        <ul className="mt-2 list-disc space-y-0.5 pl-5 text-xs text-destructive">
          {validation.errors.map((er, i) => (
            <li key={i}>{typeof er === 'string' ? er : `${er.path ? `${er.path}: ` : ''}${er.message}`}</li>
          ))}
        </ul>
      )}

      <section className="mt-4 rounded-md border p-3" aria-label="Dry-run test">
        <h3 className="text-sm font-semibold">Dry-run against a document</h3>
        {!d.id ? (
          <p className="mt-1 text-xs text-muted-foreground">Save the rule first, then test it against a document.</p>
        ) : (
          <>
            <div className="mt-2 grid gap-2 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
              <FormField label="Find document">{(p) => <Input {...p} type="search" value={docQ} onChange={(e) => setDocQ(e.target.value)} placeholder="Filename…" />}</FormField>
              <FormField label="Document">
                {(p) => (
                  <Select
                    {...p}
                    placeholder={docs.isPending ? 'Loading…' : 'Choose a document'}
                    options={(docs.data?.items ?? []).map((x) => ({ value: x.id, label: `${x.filename} (${docTypeLabel(x.doc_type)})` }))}
                    value={docId}
                    onChange={(e) => setDocId(e.target.value)}
                  />
                )}
              </FormField>
              <Button size="sm" onClick={onTest} loading={test.isPending} disabled={!docId}>
                <FlaskConical className="h-4 w-4" aria-hidden="true" /> Run test
              </Button>
            </div>
            <p className="mt-1 text-xs text-muted-foreground">Tests the saved definition. Save changes before testing.</p>
            {testResult && (
              <div className="mt-3 text-sm" role="status">
                <p className="font-medium">{testResult.matched ? 'Rule matched' : 'No match'}</p>
                {testResult.evidence.length > 0 && (
                  <ul className="mt-1 space-y-1">
                    {testResult.evidence.map((ev, i) => (
                      <li key={i} className="rounded bg-muted px-2 py-1 text-xs">
                        “{ev.text}”{' '}
                        {docId && (
                          <Link className="text-primary underline" to={viewerLink(docId, { page: ev.page_number, bbox: ev.bbox })}>
                            p.{ev.page_number ?? '?'}
                          </Link>
                        )}
                      </li>
                    ))}
                  </ul>
                )}
              </div>
            )}
          </>
        )}
      </section>
    </Dialog>
  );
}
