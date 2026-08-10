import { create } from "zustand";
import { persist } from "zustand/middleware";

const MAX_RECENT_SEARCHES = 8;

interface RecentSearchesState {
  recentSearches: string[];
  addRecentSearch: (query: string) => void;
  removeRecentSearch: (query: string) => void;
  clearRecentSearches: () => void;
}

/**
 * Deliberately its own store, not folded into either existing one:
 * useSearchSessionStore is explicitly in-memory-only by design (see its own
 * comment -- surviving unmount, not surviving app restart), and
 * state/ui-store.ts is reserved for state shared across features. This is
 * Search-scoped and meant to survive a restart, so it gets its own small
 * persisted store, same persist+partialize idiom as ui-store.ts.
 */
export const useRecentSearchesStore = create<RecentSearchesState>()(
  persist(
    (set) => ({
      recentSearches: [],
      addRecentSearch: (query) =>
        set((s) => ({
          // Most-recent-first, de-duplicated (re-running a recent search
          // moves it to the front rather than creating a second entry).
          recentSearches: [query, ...s.recentSearches.filter((q) => q !== query)].slice(
            0,
            MAX_RECENT_SEARCHES
          ),
        })),
      removeRecentSearch: (query) =>
        set((s) => ({ recentSearches: s.recentSearches.filter((q) => q !== query) })),
      clearRecentSearches: () => set({ recentSearches: [] }),
    }),
    { name: "omnifile-recent-searches" }
  )
);
