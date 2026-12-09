import { useEffect, useMemo, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { ArrowLeft, ChevronLeft, ChevronRight, ClipboardCheck, Download, RefreshCw, ZoomIn, ZoomOut } from 'lucide-react';
import { tokenUrl } from '@/shared/api/client';
import { useAuth } from '@/shared/hooks/useAuth';
import { useElementWidth } from '@/shared/hooks/useElementWidth';
import { useHotkeys } from '@/shared/hooks/useHotkeys';
import { bboxFromParam } from '@/shared/lib/bbox';
import { docTypeLabel, formatBytes, formatDateTime } from '@/shared/lib/format';
import {
  Button,
  Card,
  EmptyState,
  ErrorState,
  OVERLAY_LEGEND,
  PageCanvas,
  PageSpinner,
  PageThumb,
  RiskBadge,
  StatusBadge,
  Tabs,
  toast,
  type Overlay,
  type OverlayKind,
} from '@/shared/ui';
import { useDocument, useEntities, useFields, usePageOcr, usePages, useReprocess, useRisk } from '../api';
import { EntitiesPanel, FieldsPanel, RiskPanel, SimilarPanel, SummaryPanel, TextPanel, type Selection } from '../components/Panels';

const ZOOMS = [0.5, 0.75, 1, 1.25, 1.5, 2, 3];
type Layer = Exclude<OverlayKind, 'highlight' | 'pii'>;

export function ViewerPage() {
  const { id = '' } = useParams();
  const [sp, setSp] = useSearchParams();
  const page = Math.max(1, Number(sp.get('page')) || 1);
  const hl = sp.get('hl');
  const hlBox = bboxFromParam(sp.get('bbox'));
  const { can } = useAuth();

  const doc = useDocument(id);
  const pages = usePages(id, Boolean(doc.data));
  const [zoomIdx, setZoomIdx] = useState(2);
  const [layers, setLayers] = useState<Record<Layer, boolean>>({ ocr: false, entity: true, field: true, risk: true });
  const [selection, setSelection] = useState<Selection | null>(null);
  const [tab, setTab] = useState('summary');
  const [wrapRef, wrapWidth] = useElementWidth<HTMLDivElement>(700);

  const ocr = usePageOcr(id, page, layers.ocr && Boolean(pages.data?.length));
  const entities = useEntities(id, false, layers.entity && Boolean(doc.data));
  const fields = useFields(id, layers.field && Boolean(doc.data));
  const risk = useRisk(id, layers.risk && Boolean(doc.data));
  const reprocess = useReprocess(id);

  const pageCount = pages.data?.length ?? 0;
  const pageInfo = pages.data?.find((p) => p.page_number === page) ?? pages.data?.[0];

  const goTo = (p: number) => {
    const next = new URLSearchParams(sp);
    next.set('page', String(Math.min(Math.max(1, p), Math.max(1, pageCount))));
    setSp(next, { replace: true });
  };

  useEffect(() => {
    if (hl && hlBox) setSelection({ id: `hl:${hl}`, page, bbox: hlBox });
    // only on deep-link change
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [hl, sp.get('bbox')]);

  const select = (s: Selection) => {
    setSelection(s);
    if (s.page && s.page !== page) goTo(s.page);
  };

  useHotkeys({
    arrowright: () => goTo(page + 1),
    arrowleft: () => goTo(page - 1),
    '+': () => setZoomIdx((z) => Math.min(ZOOMS.length - 1, z + 1)),
    '=': () => setZoomIdx((z) => Math.min(ZOOMS.length - 1, z + 1)),
    '-': () => setZoomIdx((z) => Math.max(0, z - 1)),
  });

  const overlays = useMemo<Overlay[]>(() => {
    const out: Overlay[] = [];
    if (layers.ocr && ocr.data) {
      ocr.data.blocks.forEach((b, bi) => b.lines.forEach((l, li) => out.push({ id: `ocr:${bi}:${li}`, bbox: l.bbox, kind: 'ocr', label: l.text })));
    }
    if (layers.entity) {
      entities.data?.forEach((e) => {
        if (e.bbox && e.page_number === page)
          out.push({ id: `entity:${e.id}`, bbox: e.bbox, kind: e.is_pii ? 'pii' : 'entity', label: `${e.label}: ${e.text}`, onSelect: () => { setSelection({ id: `entity:${e.id}`, page, bbox: e.bbox }); setTab('entities'); } });
      });
    }
    if (layers.field) {
      fields.data?.fields.forEach((f) => {
        if (f.bbox && f.page_number === page)
          out.push({ id: `field:${f.key}`, bbox: f.bbox, kind: 'field', label: f.key, onSelect: () => { setSelection({ id: `field:${f.key}`, page, bbox: f.bbox }); setTab('fields'); } });
      });
    }
    if (layers.risk) {
      risk.data?.findings.forEach((f) =>
        f.evidence.forEach((ev, i) => {
          if (ev.bbox && ev.page_number === page)
            out.push({ id: `risk:${f.id}:${i}`, bbox: ev.bbox, kind: 'risk', label: f.title, onSelect: () => { setSelection({ id: `risk:${f.id}:${i}`, page, bbox: ev.bbox }); setTab('risk'); } });
        }),
      );
    }
    if (selection?.bbox && (selection.page ?? page) === page) {
      out.push({ id: `sel:${selection.id}`, bbox: selection.bbox, kind: 'highlight', active: true, label: hl && selection.id === `hl:${hl}` ? 'Cited passage' : 'Selected' });
    }
    return out;
  }, [layers, ocr.data, entities.data, fields.data, risk.data, selection, page, hl]);

  if (doc.isPending) return <PageSpinner />;
  if (doc.error) return <ErrorState error={doc.error} onRetry={() => void doc.refetch()} title="Could not load document" />;
  const d = doc.data;
  const displayWidth = Math.max(200, Math.round((wrapWidth - 16) * ZOOMS[zoomIdx]!));

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <Link to="/documents" className="inline-flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
            <ArrowLeft className="h-4 w-4" aria-hidden="true" /> Documents
          </Link>
          <h1 className="mt-1 truncate text-xl font-semibold" title={d.filename}>
            {d.filename}
          </h1>
          <div className="mt-1 flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            <StatusBadge status={d.status} />
            <RiskBadge level={d.risk_level} score={d.risk_score} />
            <span>{docTypeLabel(d.doc_type)}</span>
            <span>· {d.page_count ?? '—'} pages</span>
            <span>· {formatBytes(d.size_bytes)}</span>
            <span>· {formatDateTime(d.created_at)}</span>
          </div>
          {d.error_message && <p className="mt-1 text-sm text-destructive">{d.error_message}</p>}
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="outline" size="sm" asChild>
            <a href={tokenUrl(`/documents/${id}/file`)} download={d.filename}>
              <Download className="h-4 w-4" aria-hidden="true" /> Original
            </a>
          </Button>
          {can('reviewer') && (d.status === 'needs_review' || d.status === 'completed') && (
            <Button variant="outline" size="sm" asChild>
              <Link to={`/review/${id}`}>
                <ClipboardCheck className="h-4 w-4" aria-hidden="true" /> Review
              </Link>
            </Button>
          )}
          {can('analyst') && (
            <Button
              size="sm"
              variant="outline"
              loading={reprocess.isPending}
              onClick={() => reprocess.mutate(undefined, { onSuccess: () => toast.success('Reprocessing started'), onError: (e) => toast.error(e, 'Reprocess failed') })}
            >
              <RefreshCw className="h-4 w-4" aria-hidden="true" /> Reprocess
            </Button>
          )}
        </div>
      </div>

      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_22rem] xl:grid-cols-[minmax(0,1fr)_26rem]">
        <Card className="min-w-0 overflow-hidden">
          <div className="flex flex-wrap items-center gap-2 border-b px-3 py-2">
            <div className="flex items-center gap-1">
              <Button variant="ghost" size="icon" aria-label="Previous page" disabled={page <= 1} onClick={() => goTo(page - 1)}>
                <ChevronLeft className="h-4 w-4" aria-hidden="true" />
              </Button>
              <span className="text-sm tabular-nums" aria-live="polite">
                Page {page} / {pageCount || '—'}
              </span>
              <Button variant="ghost" size="icon" aria-label="Next page" disabled={page >= pageCount} onClick={() => goTo(page + 1)}>
                <ChevronRight className="h-4 w-4" aria-hidden="true" />
              </Button>
            </div>
            <div className="flex items-center gap-1">
              <Button variant="ghost" size="icon" aria-label="Zoom out" disabled={zoomIdx === 0} onClick={() => setZoomIdx((z) => z - 1)}>
                <ZoomOut className="h-4 w-4" aria-hidden="true" />
              </Button>
              <span className="w-12 text-center text-sm tabular-nums">{Math.round(ZOOMS[zoomIdx]! * 100)}%</span>
              <Button variant="ghost" size="icon" aria-label="Zoom in" disabled={zoomIdx === ZOOMS.length - 1} onClick={() => setZoomIdx((z) => z + 1)}>
                <ZoomIn className="h-4 w-4" aria-hidden="true" />
              </Button>
            </div>
            <fieldset className="flex flex-wrap items-center gap-3 text-xs sm:ml-auto">
              <legend className="sr-only">Overlay layers</legend>
              {(['ocr', 'entity', 'field', 'risk'] as Layer[]).map((l) => {
                const meta = OVERLAY_LEGEND.find((x) => x.kind === l)!;
                return (
                  <label key={l} className="flex items-center gap-1.5">
                    <input type="checkbox" className="h-3.5 w-3.5" checked={layers[l]} onChange={(e) => setLayers((s) => ({ ...s, [l]: e.target.checked }))} />
                    <span className={`inline-block h-3 w-3 rounded-sm border-2 ${meta.swatch}`} aria-hidden="true" />
                    {meta.label}
                  </label>
                );
              })}
            </fieldset>
          </div>
          <div className="flex">
            {pageCount > 1 && (
              <nav aria-label="Page thumbnails" className="hidden max-h-[75vh] w-24 shrink-0 space-y-2 overflow-y-auto border-r p-2 sm:block">
                {pages.data!.map((p) => (
                  <PageThumb key={p.page_number} documentId={id} page={p} active={p.page_number === page} onClick={() => goTo(p.page_number)} />
                ))}
              </nav>
            )}
            <div ref={wrapRef} className="max-h-[75vh] min-w-0 flex-1 overflow-auto bg-muted/50 p-2">
              {pages.isPending ? (
                <PageSpinner />
              ) : pages.error ? (
                <ErrorState error={pages.error} onRetry={() => void pages.refetch()} />
              ) : !pageInfo ? (
                <EmptyState title="Pages not ready" description="Page images appear after pre-processing finishes." />
              ) : (
                <PageCanvas documentId={id} page={pageInfo} width={displayWidth} overlays={overlays} />
              )}
            </div>
          </div>
        </Card>

        <Card className="flex min-h-[24rem] min-w-0 flex-col p-3 lg:max-h-[calc(75vh+3rem)]">
          <Tabs
            label="Document details"
            value={tab}
            onValueChange={setTab}
            className="min-h-0 flex-1"
            items={[
              { value: 'summary', label: 'Summary', content: <SummaryPanel documentId={id} /> },
              { value: 'fields', label: 'Fields', content: <FieldsPanel documentId={id} selectedId={selection?.id} onSelect={select} /> },
              { value: 'entities', label: 'Entities', content: <EntitiesPanel documentId={id} selectedId={selection?.id} onSelect={select} /> },
              { value: 'risk', label: 'Risk', content: <RiskPanel documentId={id} selectedId={selection?.id} onSelect={select} /> },
              { value: 'text', label: 'Text', content: <TextPanel documentId={id} page={page} onGoTo={goTo} /> },
              { value: 'similar', label: 'Similar', content: <SimilarPanel documentId={id} /> },
            ]}
          />
        </Card>
      </div>
    </div>
  );
}
