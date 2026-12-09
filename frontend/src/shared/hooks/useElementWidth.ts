import { useCallback, useEffect, useState } from 'react';

/**
 * Tracks an element's content width with ResizeObserver. Returns a callback ref, so it
 * works for elements that mount later (e.g. after a loading state).
 */
export function useElementWidth<T extends HTMLElement>(fallback = 800) {
  const [el, setEl] = useState<T | null>(null);
  const [width, setWidth] = useState(fallback);
  const ref = useCallback((node: T | null) => setEl(node), []);
  useEffect(() => {
    if (!el) return;
    const update = () => setWidth(el.clientWidth || fallback);
    update();
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => ro.disconnect();
  }, [el, fallback]);
  return [ref, width] as const;
}
