import { useQuery } from "@tanstack/react-query";

import { getIndexStatus } from "@/lib/api/real-library";

/**
 * How many files the backend actually has indexed.
 *
 * Separate from useLibrary()'s polling loop on purpose: that loop only runs
 * while a source this client started is mid-run, so it can never answer the
 * question for an index built any other way -- by the CLI worker (the
 * documented path when running in a browser, which has no folder picker), by
 * another machine, or by a restored database.
 */
export function useIndexedFileCount(): { count: number; isLoading: boolean } {
  const query = useQuery({
    queryKey: ["index-file-count"],
    queryFn: getIndexStatus,
    // Cheap (one count query) and the answer changes as indexing proceeds.
    refetchInterval: 5000,
    staleTime: 2000,
  });

  return { count: query.data?.indexedFiles ?? 0, isLoading: query.isLoading };
}
