import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api";
import { useDebouncedValue } from "@/lib/hooks/use-debounced-value";
import type { FilterClause } from "@/lib/api/types";

const MIN_QUERY_LENGTH = 2;
const DEBOUNCE_MS = 200;

/**
 * Debounces the raw input, suppresses queries below MIN_QUERY_LENGTH (a
 * single character against a large hybrid index returns noise, not
 * signal), and keeps the previous result set on screen while a new one
 * loads (`placeholderData: keepPreviousData`) -- results never blank out
 * between keystrokes. See docs/DESIGN_PRINCIPLES.md, "Never hide results
 * while searching."
 */
export function useSearchResults(rawQuery: string, activeFilters: FilterClause[] = []) {
  const query = useDebouncedValue(rawQuery.trim(), DEBOUNCE_MS);
  const enabled = query.length >= MIN_QUERY_LENGTH;

  const search = useQuery({
    queryKey: ["search", query, activeFilters],
    queryFn: () => apiClient.search(query, { filters: activeFilters.length ? activeFilters : undefined }),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });

  return { ...search, debouncedQuery: query, enabled };
}

/** What Search can filter on -- powers SearchFiltersPanel. Cached
 * indefinitely within a session: the set of filterable fields doesn't
 * change while the app is running. */
export function useSearchFilterDefinitions() {
  return useQuery({
    queryKey: ["search-filters"],
    queryFn: () => apiClient.getSearchFilters(),
    staleTime: Infinity,
  });
}
