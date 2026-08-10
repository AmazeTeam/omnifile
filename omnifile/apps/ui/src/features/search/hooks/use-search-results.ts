import { keepPreviousData, useQuery } from "@tanstack/react-query";

import { apiClient } from "@/lib/api";
import { useDebouncedValue } from "@/lib/hooks/use-debounced-value";
import type { SourceTypeFilter } from "@/features/search/state/search-store";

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
export function useSearchResults(rawQuery: string, sourceTypeFilter: SourceTypeFilter = "all") {
  const query = useDebouncedValue(rawQuery.trim(), DEBOUNCE_MS);
  const enabled = query.length >= MIN_QUERY_LENGTH;
  const sourceType = sourceTypeFilter === "all" ? undefined : sourceTypeFilter;

  const search = useQuery({
    queryKey: ["search", query, sourceType],
    queryFn: () => apiClient.search(query, { sourceType }),
    enabled,
    placeholderData: keepPreviousData,
    staleTime: 10_000,
  });

  return { ...search, debouncedQuery: query, enabled };
}
