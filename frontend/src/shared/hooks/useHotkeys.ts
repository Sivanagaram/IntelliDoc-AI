import { useEffect, useRef } from 'react';

/**
 * Global single-key shortcuts, ignored while typing in inputs. Keys are KeyboardEvent.key
 * values, optionally prefixed "mod+" (Ctrl or Cmd).
 */
export function useHotkeys(map: Record<string, (e: KeyboardEvent) => void>, enabled = true) {
  const ref = useRef(map);
  ref.current = map;
  useEffect(() => {
    if (!enabled) return;
    const onKey = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      const typing = t && (t.tagName === 'INPUT' || t.tagName === 'TEXTAREA' || t.tagName === 'SELECT' || t.isContentEditable);
      const mod = e.ctrlKey || e.metaKey;
      const key = (mod ? 'mod+' : '') + e.key.toLowerCase();
      const fn = ref.current[key];
      if (!fn) return;
      if (typing && !mod) return;
      e.preventDefault();
      fn(e);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [enabled]);
}
