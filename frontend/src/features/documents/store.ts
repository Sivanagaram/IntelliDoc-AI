import { create } from 'zustand';
import type { UploadResult } from '@/shared/api/types';

export interface UploadEntry extends UploadResult {
  key: string;
  uploadedAt: number;
}

interface UploadState {
  entries: UploadEntry[];
  add: (items: UploadResult[]) => void;
  dismiss: (key: string) => void;
  clear: () => void;
}

/** Results of uploads made in this browser session (UI state; server state stays in Query). */
export const useUploadStore = create<UploadState>((set) => ({
  entries: [],
  add: (items) =>
    set((s) => ({
      entries: [
        ...items.map((it, i) => ({ ...it, key: `${Date.now()}-${i}-${it.document_id ?? it.filename}`, uploadedAt: Date.now() })),
        ...s.entries,
      ].slice(0, 50),
    })),
  dismiss: (key) => set((s) => ({ entries: s.entries.filter((e) => e.key !== key) })),
  clear: () => set({ entries: [] }),
}));
