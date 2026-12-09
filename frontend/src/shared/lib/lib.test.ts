import { describe, expect, it } from 'vitest';
import { bboxFromParam, bboxToParam, bboxToRect, rectFromPoints } from './bbox';
import { fieldValueText, formatBytes, formatMs } from './format';
import { viewerLink } from './links';
import { hasRole } from './roles';

describe('roles', () => {
  it('follows admin > analyst > reviewer > viewer', () => {
    expect(hasRole('admin', 'viewer')).toBe(true);
    expect(hasRole('analyst', 'reviewer')).toBe(true);
    expect(hasRole('reviewer', 'analyst')).toBe(false);
    expect(hasRole('viewer', 'viewer')).toBe(true);
    expect(hasRole(undefined, 'viewer')).toBe(false);
  });
});

describe('bbox', () => {
  it('normalises drag rectangles in any direction and clamps', () => {
    expect(rectFromPoints({ x: 0.8, y: 0.9 }, { x: 0.2, y: -0.1 })).toEqual([0.2, 0, 0.8, 0.9]);
    expect(bboxToRect([0.1, 0.2, 0.4, 0.6])).toEqual({ x: 0.1, y: 0.2, width: expect.closeTo(0.3, 5), height: expect.closeTo(0.4, 5) });
  });
  it('round-trips through URL params', () => {
    const p = bboxToParam([0.1, 0.2, 0.3, 0.4]);
    expect(p).toBe('0.1000,0.2000,0.3000,0.4000');
    expect(bboxFromParam(p)).toEqual([0.1, 0.2, 0.3, 0.4]);
    expect(bboxFromParam('1,2')).toBeNull();
    expect(bboxFromParam(null)).toBeNull();
  });
});

describe('links', () => {
  it('builds viewer deep links', () => {
    expect(viewerLink('d1')).toBe('/documents/d1');
    expect(viewerLink('d1', { page: 3, hl: 'c9' })).toBe('/documents/d1?page=3&hl=c9');
  });
});

describe('format', () => {
  it('formats values', () => {
    expect(formatBytes(1536)).toBe('1.5 KB');
    expect(formatMs(950)).toBe('950 ms');
    expect(formatMs(4300)).toBe('4.3 s');
    expect(fieldValueText(null)).toBe('—');
    expect(fieldValueText([{ a: 1 }])).toBe('[{"a":1}]');
  });
});
