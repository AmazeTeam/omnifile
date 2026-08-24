import { create } from "zustand";

import type { FilterClause } from "@/lib/api/types";

interface SearchSessionState {
  query: string;
  setQuery: (query: string) => void;

  /** Active filter clauses -- one per field, e.g. an "extension" clause and
   * a "size_bytes" clause can be active at once. Empty = unfiltered ("All
   * types"). Built by SearchFiltersPanel from GET /search/filters'
   * response. */
  activeFilters: FilterClause[];
  setActiveFilters: (filters: FilterClause[]) => void;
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

  activeFilters: [],
  setActiveFilters: (filters) => set({ activeFilters: filters }),
}));
