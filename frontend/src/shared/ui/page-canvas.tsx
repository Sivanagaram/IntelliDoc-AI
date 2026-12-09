import { useRef, useState, type PointerEvent as ReactPointerEvent } from 'react';
import type { BBox, PageInfo } from '@/shared/api/types';
import { bboxToRect, rectFromPoints } from '@/shared/lib/bbox';
import { cn } from '@/shared/lib/cn';
import { AuthImage } from './auth-image';
import { Skeleton } from './misc';

export type OverlayKind = 'ocr' | 'entity' | 'pii' | 'field' | 'risk' | 'highlight';

export interface Overlay {
  id: string;
  bbox: BBox;
  kind: OverlayKind;
  label?: string;
  active?: boolean;
  onSelect?: () => void;
}

const KIND_STYLE: Record<OverlayKind, string> = {
  ocr: 'stroke-sky-500/70 fill-sky-400/5',
  entity: 'stroke-violet-600 fill-violet-500/10',
  pii: 'stroke-fuchsia-600 fill-fuchsia-500/15',
  field: 'stroke-emerald-600 fill-emerald-500/10',
  risk: 'stroke-red-600 fill-red-500/15',
  highlight: 'stroke-amber-500 fill-amber-300/30',
};

export const OVERLAY_LEGEND: { kind: OverlayKind; label: string; swatch: string }[] = [
  { kind: 'ocr', label: 'OCR lines', swatch: 'border-sky-500' },
  { kind: 'entity', label: 'Entities', swatch: 'border-violet-600' },
  { kind: 'pii', label: 'PII', swatch: 'border-fuchsia-600' },
  { kind: 'field', label: 'Fields', swatch: 'border-emerald-600' },
  { kind: 'risk', label: 'Risk evidence', swatch: 'border-red-600' },
  { kind: 'highlight', label: 'Highlight', swatch: 'border-amber-500' },
];

export interface PageCanvasProps {
  documentId: string;
  page: PageInfo;
  /** Display width in CSS px. */
  width: number;
  overlays: Overlay[];
  /** When true, dragging on the page draws a rectangle and calls onDraw with a normalised bbox. */
  drawMode?: boolean;
  onDraw?: (bbox: BBox) => void;
  className?: string;
}

/**
 * Page PNG from GET /documents/{id}/pages/{n}/image with an SVG overlay in normalised
 * 0..1 coordinates (viewBox 0 0 1 1), so boxes stay aligned at every zoom level.
 */
export function PageCanvas({ documentId, page, width, overlays, drawMode, onDraw, className }: PageCanvasProps) {
  const svgRef = useRef<SVGSVGElement>(null);
  const [loaded, setLoaded] = useState(false);
  const [drag, setDrag] = useState<{ a: { x: number; y: number }; b: { x: number; y: number } } | null>(null);
  const aspect = page.height_px && page.width_px ? page.height_px / page.width_px : 1.414;
  const height = Math.round(width * aspect);
  // Request a raster close to the display size (device-pixel aware), bucketed for caching.
  const dpr = typeof window !== 'undefined' ? Math.min(window.devicePixelRatio || 1, 2) : 1;
  const reqWidth = Math.min(2400, Math.ceil((width * dpr) / 200) * 200);

  const point = (e: ReactPointerEvent<SVGSVGElement>) => {
    const r = svgRef.current?.getBoundingClientRect();
    if (!r || !r.width || !r.height) return { x: 0, y: 0 };
    return { x: (e.clientX - r.left) / r.width, y: (e.clientY - r.top) / r.height };
  };

  return (
    <div className={cn('relative mx-auto bg-white shadow-md', className)} style={{ width, height }}>
      {!loaded && <Skeleton className="absolute inset-0 rounded-none" />}
      <AuthImage
        path={`/documents/${documentId}/pages/${page.page_number}/image`}
        query={{ width: reqWidth }}
        alt={`Page ${page.page_number}`}
        className="absolute inset-0 h-full w-full select-none"
        draggable={false}
        onLoad={() => setLoaded(true)}
      />
      <svg
        ref={svgRef}
        viewBox="0 0 1 1"
        preserveAspectRatio="none"
        className={cn('absolute inset-0 h-full w-full', drawMode && 'cursor-crosshair touch-none')}
        role="group"
        aria-label={`Annotations on page ${page.page_number}`}
        onPointerDown={
          drawMode
            ? (e) => {
                (e.target as Element).setPointerCapture?.(e.pointerId);
                const p = point(e);
                setDrag({ a: p, b: p });
              }
            : undefined
        }
        onPointerMove={drawMode && drag ? (e) => setDrag({ a: drag.a, b: point(e) }) : undefined}
        onPointerUp={
          drawMode && drag
            ? () => {
                const box = rectFromPoints(drag.a, drag.b);
                setDrag(null);
                if (box[2] - box[0] > 0.005 && box[3] - box[1] > 0.003) onDraw?.(box);
              }
            : undefined
        }
      >
        {overlays.map((o) => {
          const r = bboxToRect(o.bbox);
          return (
            <rect
              key={o.id}
              x={r.x}
              y={r.y}
              width={r.width}
              height={r.height}
              vectorEffect="non-scaling-stroke"
              strokeWidth={o.active ? 3 : o.kind === 'ocr' ? 1 : 2}
              className={cn(KIND_STYLE[o.kind], o.active && 'stroke-amber-500', o.onSelect && !drawMode && 'cursor-pointer')}
              onClick={o.onSelect && !drawMode ? o.onSelect : undefined}
              data-kind={o.kind}
            >
              {o.label && <title>{o.label}</title>}
            </rect>
          );
        })}
        {drag && (() => {
          const r = bboxToRect(rectFromPoints(drag.a, drag.b));
          return <rect x={r.x} y={r.y} width={r.width} height={r.height} vectorEffect="non-scaling-stroke" strokeWidth={2} strokeDasharray="4 3" className="fill-primary/10 stroke-primary" />;
        })()}
      </svg>
    </div>
  );
}

export function PageThumb({ documentId, page, active, onClick }: { documentId: string; page: PageInfo; active: boolean; onClick: () => void }) {
  const aspect = page.height_px && page.width_px ? page.height_px / page.width_px : 1.414;
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={`Go to page ${page.page_number}`}
      aria-current={active ? 'page' : undefined}
      className={cn('block w-full rounded border-2 bg-white p-0.5', active ? 'border-primary' : 'border-transparent hover:border-border')}
    >
      <AuthImage
        path={`/documents/${documentId}/pages/${page.page_number}/image`}
        query={{ width: 160 }}
        alt=""
        loading="lazy"
        className="block w-full"
        style={{ aspectRatio: `${1} / ${aspect}` }}
      />
      <span className="block text-center text-[11px] text-muted-foreground">{page.page_number}</span>
    </button>
  );
}
