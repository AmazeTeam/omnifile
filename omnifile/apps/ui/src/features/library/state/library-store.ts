import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { LibrarySource } from "@/lib/api";

interface LibrarySessionState {
  sources: LibrarySource[];
  /** Paths waiting for the one active indexing run to free up (queue, not
   * block -- see the Library discovery's resolved assumptions). */
  queue: string[];
  upsertSource: (source: LibrarySource) => void;
  removeSource: (id: string) => void;
  enqueue: (path: string) => void;
  dequeue: () => string | undefined;
}

/**
 * "Source" is a frontend-only v1 concept, confirmed as an explicit product
 * decision, not a default (see the Library UX & IA discovery doc). Nothing
 * on the backend remembers "which folders were indexed" -- this store is
 * the only place that does, so it's persisted (not just Zustand-in-memory)
 * to survive app restarts, not only in-session navigation.
 */
export const useLibraryStore = create<LibrarySessionState>()(
  persist(
    (set, get) => ({
      sources: [],
      queue: [],

      upsertSource: (source) =>
        set((s) => {
          const exists = s.sources.some((existing) => existing.id === source.id);
          return {
            sources: exists
              ? s.sources.map((existing) => (existing.id === source.id ? source : existing))
              : [...s.sources, source],
          };
        }),

      removeSource: (id) => set((s) => ({ sources: s.sources.filter((src) => src.id !== id) })),

      enqueue: (path) => set((s) => ({ queue: [...s.queue, path] })),

      dequeue: () => {
        const [next, ...rest] = get().queue;
        set({ queue: rest });
        return next;
      },
    }),
    { name: "omnifile-library-sources" }
  )
);
