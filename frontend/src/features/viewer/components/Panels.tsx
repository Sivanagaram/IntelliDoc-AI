import { useState } from 'react';
import { Link } from 'react-router-dom';
import { Check, Lightbulb, RefreshCw, X } from 'lucide-react';
import { isApiError } from '@/shared/api/client';
import type { BBox, Entity, Finding } from '@/shared/api/types';
import { useAuth } from '@/shared/hooks/useAuth';
import { docTypeLabel, fieldValueText, formatDateTime, humanize } from '@/shared/lib/format';
import { viewerLink } from '@/shared/lib/links';
import { Badge, Button, ConfidenceBar, EmptyState, ErrorState, RiskBadge, Skeleton, StatusBadge, toast } from '@/shared/ui';
import {
  useEntities,
  useExplainFinding,
  useFields,
  useRegenerateSummary,
  useRisk,
  useSimilar,
  useSummary,
  useText,
  useUpdateFinding,
} from '../api';

export interface Selection {
  id: string;
  page: number | null;
  bbox: BBox | null;
}

type Select = (s: Selection) => void;

function Loading() {
  return (
    <div className="space-y-2" aria-busy="true">
      <Skeleton className="h-5 w-3/4" />
      <Skeleton className="h-5 w-full" />
      <Skeleton className="h-5 w-2/3" />
    </div>
  );
}

function notReady(e: unknown) {
  return isApiError(e) && e.status === 404;
}

export function SummaryPanel({ documentId }: { documentId: string }) {
  const { can } = useAuth();
  const summary = useSummary(documentId, true);
  const regen = useRegenerateSummary(documentId);
  const onRegen = () =>
    regen.mutate(undefined, { onSuccess: () => toast.success('Summary regenerated'), onError: (e) => toast.error(e, 'Could not regenerate') });

  return (
    <div className="space-y-3">
      {can('analyst') && (
        <Button size="sm" variant="outline" loading={regen.isPending} onClick={onRegen}>
          <RefreshCw className="h-4 w-4" aria-hidden="true" /> Regenerate
        </Button>
      )}
      {summary.isPending ? (
        <Loading />
      ) : summary.error ? (
        notReady(summary.error) ? (
          <EmptyState title="No summary yet" description="The summary is created at the end of processing." />
        ) : (
          <ErrorState error={summary.error} onRetry={() => void summary.refetch()} />
        )
      ) : (
        summary.data && (
          <article className="space-y-3 text-sm">
            <p className="whitespace-pre-wrap leading-relaxed">{summary.data.content}</p>
            {summary.data.key_points.length > 0 && (
              <>
                <h3 className="font-semibold">Key points</h3>
                <ul className="list-disc space-y-1 pl-5">
                  {summary.data.key_points.map((p, i) => (
                    <li key={i}>{p}</li>
                  ))}
                </ul>
              </>
            )}
            <p className="text-xs text-muted-foreground">
              {summary.data.provider} · {summary.data.model} · {formatDateTime(summary.data.created_at)}
            </p>
          </article>
        )
      )}
    </div>
  );
}

export function FieldsPanel({ documentId, selectedId, onSelect }: { documentId: string; selectedId?: string; onSelect: Select }) {
  const fields = useFields(documentId);
  if (fields.isPending) return <Loading />;
  if (fields.error) return notReady(fields.error) ? <EmptyState title="No fields extracted yet" /> : <ErrorState error={fields.error} onRetry={() => void fields.refetch()} />;
  const { schema, fields: values, doc_type } = fields.data;
  const byKey = new Map(values.map((f) => [f.key, f]));
  const keys = schema.length ? schema.map((s) => s.key) : values.map((f) => f.key);
  if (!keys.length) return <EmptyState title="No fields for this document type" description={docTypeLabel(doc_type)} />;
  return (
    <dl className="divide-y text-sm">
      {keys.map((key) => {
        const sch = schema.find((s) => s.key === key);
        const f = byKey.get(key);
        const id = `field:${key}`;
        return (
          <div key={key} className={`flex flex-col gap-1 py-2 ${selectedId === id ? 'bg-accent/60' : ''}`}>
            <dt className="flex items-center gap-2 text-xs text-muted-foreground">
              {sch?.label ?? humanize(key)}
              {sch?.required && <span className="text-destructive" aria-label="required">*</span>}
              {f?.is_manual && <Badge tone="info">Edited</Badge>}
            </dt>
            <dd className="flex items-center justify-between gap-2">
              {f?.bbox ? (
                <button type="button" className="min-w-0 break-words text-left hover:underline" onClick={() => onSelect({ id, page: f.page_number, bbox: f.bbox })}>
                  {fieldValueText(f.value)}
                </button>
              ) : (
                <span className="min-w-0 break-words">{fieldValueText(f?.value)}</span>
              )}
              <ConfidenceBar value={f?.confidence} />
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

export function EntitiesPanel({ documentId, selectedId, onSelect }: { documentId: string; selectedId?: string; onSelect: Select }) {
  const [piiOnly, setPiiOnly] = useState(false);
  const [label, setLabel] = useState('');
  const entities = useEntities(documentId, piiOnly);
  const labels = [...new Set((entities.data ?? []).map((e) => e.label))].sort();
  const rows = (entities.data ?? []).filter((e) => !label || e.label === label);
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <label className="flex items-center gap-2">
          <input type="checkbox" className="h-4 w-4" checked={piiOnly} onChange={(e) => setPiiOnly(e.target.checked)} />
          PII only
        </label>
        <label className="flex items-center gap-2">
          <span className="sr-only">Entity label</span>
          <select className="h-8 rounded-md border border-input bg-background px-2 text-sm" value={label} onChange={(e) => setLabel(e.target.value)} aria-label="Filter by label">
            <option value="">All labels</option>
            {labels.map((l) => (
              <option key={l} value={l}>
                {l}
              </option>
            ))}
          </select>
        </label>
      </div>
      {entities.isPending ? (
        <Loading />
      ) : entities.error ? (
        <ErrorState error={entities.error} onRetry={() => void entities.refetch()} />
      ) : rows.length === 0 ? (
        <EmptyState title={piiOnly ? 'No PII found' : 'No entities'} />
      ) : (
        <ul className="divide-y text-sm">
          {rows.map((e: Entity) => (
            <li key={e.id} className={`flex items-start justify-between gap-2 py-2 ${selectedId === `entity:${e.id}` ? 'bg-accent/60' : ''}`}>
              <button
                type="button"
                className="min-w-0 text-left disabled:cursor-default"
                disabled={!e.bbox}
                onClick={() => onSelect({ id: `entity:${e.id}`, page: e.page_number, bbox: e.bbox })}
              >
                <span className="block break-words font-medium">{e.text}</span>
                <span className="text-xs text-muted-foreground">
                  {e.label}
                  {e.normalized && e.normalized !== e.text ? ` · ${e.normalized}` : ''}
                  {e.page_number ? ` · p.${e.page_number}` : ''}
                </span>
              </button>
              <div className="flex shrink-0 flex-col items-end gap-1">
                {e.is_pii && <Badge tone="critical">PII</Badge>}
                <ConfidenceBar value={e.confidence} />
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function RiskPanel({ documentId, selectedId, onSelect }: { documentId: string; selectedId?: string; onSelect: Select }) {
  const { can } = useAuth();
  const risk = useRisk(documentId);
  const update = useUpdateFinding(documentId);
  const explain = useExplainFinding(documentId);
  if (risk.isPending) return <Loading />;
  if (risk.error) return notReady(risk.error) ? <EmptyState title="Not risk-assessed yet" /> : <ErrorState error={risk.error} onRetry={() => void risk.refetch()} />;
  const a = risk.data;
  const setStatus = (f: Finding, status: 'confirmed' | 'dismissed') =>
    update.mutate({ id: f.id, body: { status } }, { onSuccess: () => toast.success(`Finding ${status}`), onError: (e) => toast.error(e) });

  return (
    <div className="space-y-4 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <RiskBadge level={a.level} score={a.score} />
        <span className="text-xs text-muted-foreground">
          Rules {Math.round(a.component_scores.rules)} · Anomaly {Math.round(a.component_scores.anomaly)} · Text model {Math.round(a.component_scores.text_model)}
        </span>
      </div>
      {a.findings.length === 0 ? (
        <EmptyState title="No findings" description="No risk signals were detected." />
      ) : (
        <ul className="space-y-3">
          {a.findings.map((f) => (
            <li key={f.id} className="rounded-md border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <RiskBadge level={f.severity} />
                <StatusBadge status={f.status} />
                <Badge>{humanize(f.category)}</Badge>
                <span className="text-xs text-muted-foreground">{f.code}</span>
              </div>
              <p className="mt-1.5 font-medium">{f.title}</p>
              {f.evidence.length > 0 && (
                <ul className="mt-2 space-y-1">
                  {f.evidence.map((ev, i) => {
                    const id = `risk:${f.id}:${i}`;
                    return (
                      <li key={i}>
                        <button
                          type="button"
                          disabled={!ev.bbox && !ev.page_number}
                          onClick={() => onSelect({ id, page: ev.page_number, bbox: ev.bbox })}
                          className={`w-full rounded bg-muted px-2 py-1 text-left text-xs ${selectedId === id ? 'ring-2 ring-amber-500' : ''}`}
                        >
                          “{ev.text}”{ev.page_number ? ` · p.${ev.page_number}` : ''}
                        </button>
                        {ev.related_document_id && (
                          <Link className="text-xs text-primary underline" to={viewerLink(ev.related_document_id)}>
                            Related document
                          </Link>
                        )}
                      </li>
                    );
                  })}
                </ul>
              )}
              {f.explanation && <p className="mt-2 rounded bg-accent/50 p-2 text-xs leading-relaxed">{f.explanation}</p>}
              <div className="mt-2 flex flex-wrap gap-2">
                {!f.explanation && (
                  <Button size="sm" variant="ghost" loading={explain.isPending && explain.variables === f.id} onClick={() => explain.mutate(f.id, { onError: (e) => toast.error(e, 'Explain failed') })}>
                    <Lightbulb className="h-4 w-4" aria-hidden="true" /> Explain
                  </Button>
                )}
                {can('reviewer') && f.status === 'open' && (
                  <>
                    <Button size="sm" variant="outline" onClick={() => setStatus(f, 'confirmed')} disabled={update.isPending}>
                      <Check className="h-4 w-4" aria-hidden="true" /> Confirm
                    </Button>
                    <Button size="sm" variant="ghost" onClick={() => setStatus(f, 'dismissed')} disabled={update.isPending}>
                      <X className="h-4 w-4" aria-hidden="true" /> Dismiss
                    </Button>
                  </>
                )}
                <Link className="ml-auto self-center text-xs text-primary underline-offset-2 hover:underline" to={`/risk/findings/${f.id}?document=${documentId}`}>
                  Details
                </Link>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function TextPanel({ documentId, page, onGoTo }: { documentId: string; page: number; onGoTo: (p: number) => void }) {
  const text = useText(documentId, true);
  if (text.isPending) return <Loading />;
  if (text.error) return <ErrorState error={text.error} onRetry={() => void text.refetch()} />;
  if (!text.data.pages.length) return <EmptyState title="No text extracted yet" />;
  return (
    <div className="space-y-4">
      {text.data.pages.map((p) => (
        <section key={p.page_number} aria-label={`Page ${p.page_number} text`}>
          <button type="button" className={`mb-1 text-xs font-semibold ${p.page_number === page ? 'text-primary' : 'text-muted-foreground'}`} onClick={() => onGoTo(p.page_number)}>
            Page {p.page_number}
          </button>
          <p className="whitespace-pre-wrap text-sm leading-relaxed">{p.text || <span className="text-muted-foreground">(no text)</span>}</p>
        </section>
      ))}
    </div>
  );
}

export function SimilarPanel({ documentId }: { documentId: string }) {
  const similar = useSimilar(documentId, true);
  if (similar.isPending) return <Loading />;
  if (similar.error) return <ErrorState error={similar.error} onRetry={() => void similar.refetch()} />;
  if (!similar.data.items.length) return <EmptyState title="No similar documents" />;
  return (
    <ul className="divide-y text-sm">
      {similar.data.items.map(({ document: d, score }) => (
        <li key={d.id} className="flex items-center justify-between gap-2 py-2">
          <div className="min-w-0">
            <Link to={viewerLink(d.id)} className="block truncate font-medium hover:underline">
              {d.filename}
            </Link>
            <span className="text-xs text-muted-foreground">{docTypeLabel(d.doc_type)}</span>
          </div>
          <div className="flex shrink-0 flex-col items-end gap-1">
            <RiskBadge level={d.risk_level} />
            <span className="text-xs tabular-nums text-muted-foreground">{(score * 100).toFixed(0)}% similar</span>
          </div>
        </li>
      ))}
    </ul>
  );
}
