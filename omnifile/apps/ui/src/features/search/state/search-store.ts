import { create } from "zustand";

export type SourceTypeFilter = "all" | "document" | "image";

interface SearchSessionState {
  query: string;
  setQuery: (query: string) => void;

  sourceTypeFilter: SourceTypeFilter;
  setSourceTypeFilter: (filter: SourceTypeFilter) => void;
}

/**
 * Not in state/ui-store.ts (that's for state genuinely shared across
 * features) -- this is scoped to Search, but still needs to be a Zustand
 * store rather than component state for one reason: navigating to another
 * screen and back unmounts SearchPage, and plain useState can't survive
 * that. See docs/DESIGN_PRINCIPLES.md, "Context never disappears."
 * Selection and scroll position deliberately aren't persisted here --
 * they re-derive deterministically (top result selected) once the query
 * is restored and TanStack Query serves results back from cache.
 */
export const useSearchSessionStore = create<SearchSessionState>((set) => ({
  query: "",
  setQuery: (query) => set({ query }),

  sourceTypeFilter: "all",
  setSourceTypeFilter: (filter) => set({ sourceTypeFilter: filter }),
}));
