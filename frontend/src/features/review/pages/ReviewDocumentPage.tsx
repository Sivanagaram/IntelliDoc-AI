import { useMemo, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { ArrowLeft, CheckCheck, ChevronLeft, ChevronRight, Keyboard, PenSquare, Trash2 } from 'lucide-react';
import { DOC_TYPES, type BBox, type DocType, type FieldSchema } from '@/shared/api/types';
import { useElementWidth } from '@/shared/hooks/useElementWidth';
import { useHotkeys } from '@/shared/hooks/useHotkeys';
import { docTypeLabel, formatPercent } from '@/shared/lib/format';
import {
  Badge,
  Button,
  Card,
  CardHeader,
  ConfidenceBar,
  Dialog,
  EmptyState,
  ErrorState,
  FormField,
  Input,
  PageCanvas,
  PageSpinner,
  Select,
  Skeleton,
  StatusBadge,
  enumOptions,
  toast,
  type Overlay,
} from '@/shared/ui';
import {
  useAddEntity,
  useClassification,
  useCompleteReview,
  useDeleteEntity,
  useReclassify,
  useReviewDocument,
  useReviewEntities,
  useReviewFields,
  useReviewPages,
  useUpdateField,
} from '../api';
import { FieldEditor } from '../components/FieldEditor';

const ENTITY_LABELS = ['PERSON', 'ORG', 'DATE', 'MONEY', 'ADDRESS', 'EMAIL', 'PHONE', 'IBAN', 'SWIFT', 'PAN', 'GSTIN', 'VAT', 'INVOICE_NO', 'POLICY_NO', 'OTHER'];

const SHORTCUTS: [string, string][] = [
  ['j / k', 'Next / previous field'],
  ['e or Enter', 'Edit selected field'],
  ['Esc', 'Cancel edit'],
  ['n', 'Draw a new entity box'],
  ['← / →', 'Previous / next page'],
  ['Ctrl/⌘ + Enter', 'Complete review'],
  ['?', 'Show shortcuts'],
];

export function ReviewDocumentPage() {
  const { id = '' } = useParams();
  const navigate = useNavigate();
  const doc = useReviewDocument(id);
  const pages = useReviewPages(id);
  const cls = useClassification(id);
  const fields = useReviewFields(id);
  const entities = useReviewEntities(id);
  const reclassify = useReclassify(id);
  const updateField = useUpdateField(id);
  const addEntity = useAddEntity(id);
  const deleteEntity = useDeleteEntity(id);
  const complete = useCompleteReview(id);

  const [page, setPage] = useState(1);
  const [activeIdx, setActiveIdx] = useState(0);
  const [editingKey, setEditingKey] = useState<string | null>(null);
  const [drawMode, setDrawMode] = useState(false);
  const [draft, setDraft] = useState<{ bbox: BBox; label: string; text: string } | null>(null);
  const [helpOpen, setHelpOpen] = useState(false);
  const [wrapRef, wrapWidth] = useElementWidth<HTMLDivElement>(600);

  const schema: FieldSchema[] = useMemo(() => {
    if (!fields.data) return [];
    if (fields.data.schema.length) return fields.data.schema;
    return fields.data.fields.map((f) => ({ key: f.key, label: f.key, type: 'string' as const, required: false }));
  }, [fields.data]);
  const byKey = useMemo(() => new Map((fields.data?.fields ?? []).map((f) => [f.key, f])), [fields.data]);
  const activeSchema = schema[activeIdx];
  const activeField = activeSchema ? byKey.get(activeSchema.key) : undefined;

  const pageCount = pages.data?.length ?? 0;
  const pageInfo = pages.data?.find((p) => p.page_number === page) ?? pages.data?.[0];

  const activate = (idx: number) => {
    const s = schema[idx];
    if (!s) return;
    setActiveIdx(idx);
    const f = byKey.get(s.key);
    if (f?.page_number && f.page_number !== page) setPage(f.page_number);
  };

  const onComplete = () =>
    complete.mutate(undefined, {
      onSuccess: () => {
        toast.success('Review completed');
        navigate('/review');
      },
      onError: (e) => toast.error(e, 'Could not complete review'),
    });

  useHotkeys(
    {
      j: () => activate(Math.min(schema.length - 1, activeIdx + 1)),
      k: () => activate(Math.max(0, activeIdx - 1)),
      e: () => activeSchema && setEditingKey(activeSchema.key),
      enter: () => activeSchema && !editingKey && setEditingKey(activeSchema.key),
      n: () => setDrawMode((v) => !v),
      arrowright: () => setPage((p) => Math.min(pageCount || 1, p + 1)),
      arrowleft: () => setPage((p) => Math.max(1, p - 1)),
      'mod+enter': onComplete,
      '?': () => setHelpOpen(true),
      escape: () => {
        setEditingKey(null);
        setDrawMode(false);
      },
    },
    !draft && !helpOpen,
  );

  const overlays = useMemo<Overlay[]>(() => {
    const out: Overlay[] = [];
    (fields.data?.fields ?? []).forEach((f) => {
      if (f.bbox && f.page_number === page) {
        const idx = schema.findIndex((s) => s.key === f.key);
        out.push({ id: `field:${f.key}`, bbox: f.bbox, kind: 'field', label: f.key, active: activeSchema?.key === f.key, onSelect: () => activate(idx) });
      }
    });
    (entities.data ?? []).forEach((e) => {
      if (e.bbox && e.page_number === page) out.push({ id: `entity:${e.id}`, bbox: e.bbox, kind: e.is_pii ? 'pii' : 'entity', label: `${e.label}: ${e.text}` });
    });
    if (draft) out.push({ id: 'draft', bbox: draft.bbox, kind: 'highlight', active: true });
    return out;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fields.data, entities.data, page, activeSchema?.key, draft, schema]);

  if (doc.isPending) return <PageSpinner />;
  if (doc.error) return <ErrorState error={doc.error} onRetry={() => void doc.refetch()} />;
  const d = doc.data;
  const displayWidth = Math.max(240, wrapWidth - 16);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link to="/review" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Review queue
          </Link>
          <h1 className="mt-1 truncate text-xl font-semibold">Review: {d.filename}</h1>
          <div className="mt-1 flex items-center gap-2">
            <StatusBadge status={d.status} />
            <Link to={`/documents/${id}`} className="text-xs text-primary hover:underline">
              Open in viewer
            </Link>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="ghost" size="sm" onClick={() => setHelpOpen(true)}>
            <Keyboard className="h-4 w-4" aria-hidden="true" /> Shortcuts
          </Button>
          <Button onClick={onComplete} loading={complete.isPending} disabled={d.status === 'completed'}>
            <CheckCheck className="h-4 w-4" aria-hidden="true" /> Complete review
          </Button>
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_24rem]">
        <Card className="min-w-0 overflow-hidden">
          <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
            <Button variant="ghost" size="icon" aria-label="Previous page" disabled={page <= 1} onClick={() => setPage(page - 1)}>
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            </Button>
            <span className="text-sm tabular-nums">
              Page {page} / {pageCount || '—'}
            </span>
            <Button variant="ghost" size="icon" aria-label="Next page" disabled={page >= pageCount} onClick={() => setPage(page + 1)}>
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            </Button>
            <Button className="ml-auto" size="sm" variant={drawMode ? 'default' : 'outline'} aria-pressed={drawMode} onClick={() => setDrawMode((v) => !v)}>
              <PenSquare className="h-4 w-4" aria-hidden="true" /> {drawMode ? 'Drawing… (Esc)' : 'Add entity'}
            </Button>
          </div>
          {drawMode && <p className="border-b bg-accent/50 px-3 py-1.5 text-xs">Drag on the page to mark the entity's location.</p>}
          <div ref={wrapRef} className="max-h-[75vh] overflow-auto bg-muted/50 p-2">
            {pages.isPending ? (
              <PageSpinner />
            ) : pages.error ? (
              <ErrorState error={pages.error} onRetry={() => void pages.refetch()} />
            ) : !pageInfo ? (
              <EmptyState title="No pages" />
            ) : (
              <PageCanvas
                documentId={id}
                page={pageInfo}
                width={displayWidth}
                overlays={overlays}
                drawMode={drawMode}
                onDraw={(bbox) => {
                  setDrawMode(false);
                  setDraft({ bbox, label: 'OTHER', text: '' });
                }}
              />
            )}
          </div>
        </Card>

        <div className="space-y-4">
          <Card>
            <CardHeader title="Classification" />
            <div className="space-y-3 p-4 text-sm">
              {cls.isPending ? (
                <Skeleton className="h-9 w-full" />
              ) : cls.error ? (
                <p className="text-muted-foreground">No classification yet.</p>
              ) : (
                <div className="flex flex-wrap items-center gap-2">
                  <span className="font-medium">{docTypeLabel(cls.data.doc_type)}</span>
                  <ConfidenceBar value={cls.data.confidence} />
                  {cls.data.is_manual && <Badge tone="info">Manual</Badge>}
                  <span className="text-xs text-muted-foreground">model {cls.data.model_version}</span>
                </div>
              )}
              {cls.data && Object.keys(cls.data.probabilities).length > 0 && (
                <p className="text-xs text-muted-foreground">
                  {Object.entries(cls.data.probabilities)
                    .sort((a, b) => (b[1] ?? 0) - (a[1] ?? 0))
                    .slice(0, 3)
                    .map(([t, p]) => `${docTypeLabel(t as DocType)} ${formatPercent(p ?? 0)}`)
                    .join(' · ')}
                </p>
              )}
              <FormField label="Reclassify as" hint="Changing the type re-runs extraction and summary.">
                {(p) => (
                  <Select
                    {...p}
                    options={enumOptions(DOC_TYPES, docTypeLabel)}
                    value={cls.data?.doc_type ?? d.doc_type ?? ''}
                    placeholder={cls.data || d.doc_type ? undefined : 'Choose a type'}
                    disabled={reclassify.isPending}
                    onChange={(e) =>
                      reclassify.mutate(e.target.value as DocType, {
                        onSuccess: () => toast.success('Reclassified; extraction will re-run'),
                        onError: (err) => toast.error(err, 'Reclassify failed'),
                      })
                    }
                  />
                )}
              </FormField>
            </div>
          </Card>

          <Card>
            <CardHeader title="Fields" description="Click a field to locate it; press e to edit." />
            <div className="max-h-[50vh] space-y-1 overflow-y-auto p-2">
              {fields.isPending ? (
                <Skeleton className="h-24 w-full" />
              ) : fields.error ? (
                <ErrorState error={fields.error} onRetry={() => void fields.refetch()} />
              ) : schema.length === 0 ? (
                <EmptyState title="No fields for this document type" />
              ) : (
                schema.map((s, i) => (
                  <FieldEditor
                    key={s.key}
                    schema={s}
                    field={byKey.get(s.key)}
                    active={i === activeIdx}
                    editing={editingKey === s.key}
                    saving={updateField.isPending && updateField.variables?.key === s.key}
                    onActivate={() => activate(i)}
                    onEdit={() => {
                      activate(i);
                      setEditingKey(s.key);
                    }}
                    onCancel={() => setEditingKey(null)}
                    onSave={(value) =>
                      updateField.mutate(
                        { key: s.key, value },
                        { onSuccess: () => { setEditingKey(null); toast.success('Field saved'); }, onError: (e) => toast.error(e, 'Save failed') },
                      )
                    }
                  />
                ))
              )}
            </div>
            {activeField && !activeField.bbox && <p className="border-t px-4 py-2 text-xs text-muted-foreground">This field has no source location.</p>}
          </Card>

          <Card>
            <CardHeader title="Entities" />
            <ul className="max-h-72 divide-y overflow-y-auto text-sm">
              {entities.isPending ? (
                <li className="p-4">
                  <Skeleton className="h-10 w-full" />
                </li>
              ) : entities.error ? (
                <li>
                  <ErrorState error={entities.error} onRetry={() => void entities.refetch()} />
                </li>
              ) : !entities.data.length ? (
                <li>
                  <EmptyState title="No entities" description="Use “Add entity” to mark one." />
                </li>
              ) : (
                entities.data.map((e) => (
                  <li key={e.id} className="flex items-center gap-2 px-4 py-2">
                    <div className="min-w-0 flex-1">
                      <span className="block truncate font-medium">{e.text}</span>
                      <span className="text-xs text-muted-foreground">
                        {e.label}
                        {e.page_number ? ` · p.${e.page_number}` : ''} · {e.source}
                      </span>
                    </div>
                    {e.is_pii && <Badge tone="critical">PII</Badge>}
                    <Button
                      size="icon"
                      variant="ghost"
                      className="h-8 w-8"
                      aria-label={`Delete entity ${e.text}`}
                      disabled={deleteEntity.isPending}
                      onClick={() => deleteEntity.mutate(e.id, { onSuccess: () => toast.success('Entity deleted'), onError: (err) => toast.error(err) })}
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </Button>
                  </li>
                ))
              )}
            </ul>
          </Card>
        </div>
      </div>

      <Dialog
        open={Boolean(draft)}
        onOpenChange={(o) => !o && setDraft(null)}
        title="New entity"
        description={`Page ${page}`}
        footer={
          <>
            <Button variant="outline" onClick={() => setDraft(null)}>
              Cancel
            </Button>
            <Button
              loading={addEntity.isPending}
              disabled={!draft?.text.trim()}
              onClick={() =>
                draft &&
                addEntity.mutate(
                  { label: draft.label, text: draft.text.trim(), page_number: page, bbox: draft.bbox },
                  { onSuccess: () => { setDraft(null); toast.success('Entity added'); }, onError: (e) => toast.error(e, 'Could not add entity') },
                )
              }
            >
              Add entity
            </Button>
          </>
        }
      >
        {draft && (
          <div className="space-y-3">
            <FormField label="Label">
              {(p) => <Select {...p} options={ENTITY_LABELS.map((l) => ({ value: l, label: l }))} value={draft.label} onChange={(e) => setDraft({ ...draft, label: e.target.value })} />}
            </FormField>
            <FormField label="Text">
              {(p) => <Input {...p} autoFocus value={draft.text} onChange={(e) => setDraft({ ...draft, text: e.target.value })} />}
            </FormField>
          </div>
        )}
      </Dialog>

      <Dialog open={helpOpen} onOpenChange={setHelpOpen} title="Keyboard shortcuts">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
          {SHORTCUTS.map(([k, v]) => (
            <div key={k} className="contents">
              <dt>
                <kbd className="rounded border bg-muted px-1.5 py-0.5 text-xs">{k}</kbd>
              </dt>
              <dd>{v}</dd>
            </div>
          ))}
        </dl>
      </Dialog>
    </div>
  );
}
