import { ResultRow } from "@/features/search/components/ResultRow";
import type { GroupedSearchResult } from "@/features/search/lib/group-results";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";

export function resultRowId(index: number): string {
  return `search-result-${index}`;
}

interface ResultsListProps {
  groups: GroupedSearchResult[];
  query: string;
  selectedIndex: number;
  onSelect: (index: number) => void;
  onOpen: (index: number) => void;
  onReveal: (index: number) => void;
  /** Previous results are still showing while a new query settles -- render dimmed, not hidden. */
  stale?: boolean;
  loading?: boolean;
}

export function ResultsList({
  groups,
  query,
  selectedIndex,
  onSelect,
  onOpen,
  onReveal,
  stale,
  loading,
}: ResultsListProps) {
  // Relative to this result set's own top match -- same reasoning as Ask's
  // evidence-source badges (see AskEntry.tsx): score is an RRF fusion score
  // under the default hybrid strategy, not a 0-1 confidence.
  const maxScore = Math.max(...groups.map((g) => g.best.score), 0);
  if (loading) {
    return (
      <div className="flex flex-col gap-3 p-3" aria-hidden="true">
        {[0, 1, 2].map((i) => (
          <div key={i} className="flex flex-col gap-2 p-3">
            <Skeleton className="h-3 w-2/5" />
            <Skeleton className="h-2.5 w-full" />
          </div>
        ))}
      </div>
    );
  }

  return (
    <>
      <div
        id="search-results-listbox"
        role="listbox"
        aria-label="Search results"
        className={cn(
          "flex flex-col gap-1 overflow-y-auto p-2 transition-opacity duration-base ease-standard",
          stale && "opacity-50"
        )}
      >
        {groups.map((group, index) => (
          <ResultRow
            key={group.jobId}
            id={resultRowId(index)}
            group={group}
            query={query}
            selected={index === selectedIndex}
            onSelect={() => onSelect(index)}
            onOpen={() => onOpen(index)}
            onReveal={() => onReveal(index)}
            matchPercent={maxScore > 0 ? Math.round((group.best.score / maxScore) * 100) : null}
          />
        ))}
      </div>
      {/* Announces result-count changes after each debounced search settles --
          sighted users see the list update; screen-reader users need this. */}
      <div role="status" aria-live="polite" className="sr-only">
        {groups.length} result{groups.length === 1 ? "" : "s"}
      </div>
    </>
  );
}
