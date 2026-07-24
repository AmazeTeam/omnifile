import type { SearchResult } from "@/lib/api/types";

export interface GroupedSearchResult {
  jobId: string;
  /** The best-ranked chunk in the group -- drives the row's name/rank/score. */
  best: SearchResult;
  /** All matching chunks for this file, in rank order. */
  chunks: SearchResult[];
}

/**
 * Retrieval is chunk-level (see lib/api/types.ts) -- the same file can
 * legitimately appear multiple times in a raw result list, once per
 * matching chunk. Users think in documents, not chunks, so results are
 * grouped by file for display. Results arrive already rank-ordered; a
 * file's group is keyed off wherever its first (best) chunk appears,
 * and later chunks of the same file are appended to that group rather
 * than creating a new, lower-ranked entry.
 */
export function groupResultsByFile(results: SearchResult[]): GroupedSearchResult[] {
  const order: string[] = [];
  const groups = new Map<string, GroupedSearchResult>();

  for (const result of results) {
    const existing = groups.get(result.jobId);
    if (existing) {
      existing.chunks.push(result);
      continue;
    }
    groups.set(result.jobId, { jobId: result.jobId, best: result, chunks: [result] });
    order.push(result.jobId);
  }

  return order.map((jobId) => groups.get(jobId)!);
}
