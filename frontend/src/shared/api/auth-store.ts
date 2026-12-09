import { create } from 'zustand';
import type { TokenPair, UserMe } from './types';

const STORAGE_KEY = 'intellidoc.auth';

interface PersistedTokens {
  accessToken: string | null;
  refreshToken: string | null;
  /** epoch ms when the access token expires (from expires_in). */
  expiresAt: number | null;
}

export interface AuthState extends PersistedTokens {
  user: UserMe | null;
  setTokens: (pair: TokenPair) => void;
  setUser: (user: UserMe | null) => void;
  clear: () => void;
}

function load(): PersistedTokens {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw) as Partial<PersistedTokens>;
      return {
        accessToken: parsed.accessToken ?? null,
        refreshToken: parsed.refreshToken ?? null,
        expiresAt: parsed.expiresAt ?? null,
      };
    }
  } catch {
    /* storage unavailable */
  }
  return { accessToken: null, refreshToken: null, expiresAt: null };
}

function save(t: PersistedTokens) {
  try {
    if (t.accessToken || t.refreshToken) localStorage.setItem(STORAGE_KEY, JSON.stringify(t));
    else localStorage.removeItem(STORAGE_KEY);
  } catch {
    /* storage unavailable */
  }
}

/**
 * Session state. Tokens are persisted to localStorage so a reload keeps the session;
 * the user profile is re-fetched from /auth/me.
 */
export const useAuthStore = create<AuthState>((set) => ({
  ...load(),
  user: null,
  setTokens: (pair) => {
    const next: PersistedTokens = {
      accessToken: pair.access_token,
      refreshToken: pair.refresh_token,
      expiresAt: Date.now() + pair.expires_in * 1000,
    };
    save(next);
    set(next);
  },
  setUser: (user) => set({ user }),
  clear: () => {
    const empty: PersistedTokens = { accessToken: null, refreshToken: null, expiresAt: null };
    save(empty);
    set({ ...empty, user: null });
  },
}));
