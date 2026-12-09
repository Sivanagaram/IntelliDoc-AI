import type { BBox } from '@/shared/api/types';

export function isBBox(v: unknown): v is BBox {
  return Array.isArray(v) && v.length === 4 && v.every((n) => typeof n === 'number' && Number.isFinite(n));
}

export function clamp01(n: number): number {
  return Math.min(1, Math.max(0, n));
}

/** Normalised rectangle from two drag points (any direction), clamped to 0..1. */
export function rectFromPoints(a: { x: number; y: number }, b: { x: number; y: number }): BBox {
  return [clamp01(Math.min(a.x, b.x)), clamp01(Math.min(a.y, b.y)), clamp01(Math.max(a.x, b.x)), clamp01(Math.max(a.y, b.y))];
}

export function bboxToRect(b: BBox): { x: number; y: number; width: number; height: number } {
  const [x0, y0, x1, y1] = b;
  return { x: clamp01(x0), y: clamp01(y0), width: Math.max(0, clamp01(x1) - clamp01(x0)), height: Math.max(0, clamp01(y1) - clamp01(y0)) };
}

/** Encode a bbox into a URL param ("x0,y0,x1,y1") and back. */
export function bboxToParam(b: BBox | null | undefined): string | undefined {
  return b ? b.map((n) => n.toFixed(4)).join(',') : undefined;
}

export function bboxFromParam(s: string | null | undefined): BBox | null {
  if (!s) return null;
  const parts = s.split(',').map(Number);
  return isBBox(parts) ? parts : null;
}
