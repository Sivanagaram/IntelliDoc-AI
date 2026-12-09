import { create } from 'zustand';

type Theme = 'light' | 'dark';
const KEY = 'intellidoc.theme';

function initial(): Theme {
  try {
    const t = localStorage.getItem(KEY);
    if (t === 'light' || t === 'dark') return t;
    return window.matchMedia?.('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

function apply(t: Theme) {
  document.documentElement.classList.toggle('dark', t === 'dark');
}

interface ThemeState {
  theme: Theme;
  toggle: () => void;
}

export const useTheme = create<ThemeState>((set, get) => {
  const t = initial();
  if (typeof document !== 'undefined') apply(t);
  return {
    theme: t,
    toggle: () => {
      const next: Theme = get().theme === 'dark' ? 'light' : 'dark';
      try {
        localStorage.setItem(KEY, next);
      } catch {
        /* ignore */
      }
      apply(next);
      set({ theme: next });
    },
  };
});
