import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";

import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";
import { InspectorPanel } from "@/features/search/components/InspectorPanel";
import { ResultsList, resultRowId } from "@/features/search/components/ResultsList";
import { SearchBar } from "@/features/search/components/SearchBar";
import { SearchWorkspace } from "@/features/search/components/SearchWorkspace";
import { useResultSelection } from "@/features/search/hooks/use-result-selection";
import { useSearchResults } from "@/features/search/hooks/use-search-results";
import { groupResultsByFile } from "@/features/search/lib/group-results";
import { runPlatformAction } from "@/features/search/lib/platform-action";
import { useSearchSessionStore } from "@/features/search/state/search-store";
import { apiClient } from "@/lib/api";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { platform } from "@/lib/platform";

export function SearchPage() {
  const navigate = useNavigate();
  const query = useSearchSessionStore((s) => s.query);
  const setQuery = useSearchSessionStore((s) => s.setQuery);

  const health = useBackendHealth();
  const sources = useQuery({ queryKey: ["sources"], queryFn: () => apiClient.listSources() });
  const search = useSearchResults(query);

  const groups = groupResultsByFile(search.data ?? []);
  const selection = useResultSelection(search.debouncedQuery, groups.length);
  const selectedGroup = groups[selection.selectedIndex] ?? null;

  function openIndex(index: number) {
    const group = groups[index];
    if (!group) return;
    void runPlatformAction(() => platform.openFile({ path: group.best.path }), "open the file");
  }

  function revealIndex(index: number) {
    const group = groups[index];
    if (!group) return;
    void runPlatformAction(() => platform.revealFile({ path: group.best.path }), "reveal the file");
  }

  // ---- Backend unreachable: input stays visible (disabled), not hidden --
  // Search "disappearing" reads as "the app broke," not "the backend is down".
  if (!health.isLoading && !health.data?.reachable) {
    return (
      <div className="flex h-full flex-col gap-4 p-6">
        <SearchBar
          value={query}
          onValueChange={setQuery}
          onEnter={() => {}}
          onArrowUp={() => {}}
          onArrowDown={() => {}}
          onRevealShortcut={() => {}}
          disabled
        />
        <div className="flex flex-1 items-center justify-center">
          <ErrorState
            className="max-w-md"
            title="Backend unavailable"
            description="OmniFile can't reach its indexing/search backend right now. Search will resume automatically once it's back."
          />
        </div>
      </div>
    );
  }

  // ---- Nothing indexed yet: redirect intent to Library, not a dead search box.
  if (!sources.isLoading && sources.data?.length === 0) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState
          className="max-w-md"
          title="Nothing indexed yet"
          description="Add a folder in Library to start searching your files."
          action={
            <Button size="sm" onClick={() => navigate("/library")}>
              Go to Library
            </Button>
          }
        />
      </div>
    );
  }

  const indexingSources = (sources.data ?? []).filter((s) => s.health === "indexing");
  const hasQuery = search.enabled;
  const isInitialLoad = search.isLoading && !search.data;
  const noResults = hasQuery && search.data && search.data.length === 0;

  return (
    <div className="flex h-full flex-col gap-4 p-6">
      <SearchBar
        value={query}
        onValueChange={setQuery}
        onEnter={() => openIndex(selection.selectedIndex)}
        onArrowUp={() => selection.moveSelection(-1)}
        onArrowDown={() => selection.moveSelection(1)}
        onRevealShortcut={() => revealIndex(selection.selectedIndex)}
        activeDescendantId={groups.length > 0 ? resultRowId(selection.selectedIndex) : undefined}
      />

      {indexingSources.length > 0 && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-md bg-warning/10 px-3 py-1.5 text-xs text-warning"
        >
          <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />
          {indexingSources.length} file source{indexingSources.length > 1 ? "s" : ""} still indexing
          — results may be incomplete.
        </div>
      )}

      {!hasQuery ? (
        <div className="flex flex-1 items-center justify-center">
          <EmptyState title="Start typing to search your files" />
        </div>
      ) : search.isError ? (
        <div className="flex flex-1 items-center justify-center">
          <ErrorState
            className="max-w-md"
            title="Search failed"
            description={search.error instanceof Error ? search.error.message : undefined}
            action={
              <Button size="sm" onClick={() => search.refetch()}>
                Try again
              </Button>
            }
          />
        </div>
      ) : noResults ? (
        <div className="flex flex-1 items-center justify-center">
          <EmptyState
            className="max-w-md"
            title="No matching documents found."
            description="Try different keywords, or"
            action={
              <Button size="sm" onClick={() => navigate("/ask")}>
                Ask OmniFile
              </Button>
            }
          />
        </div>
      ) : (
        <SearchWorkspace
          resultsPane={
            <ResultsList
              groups={groups}
              query={search.debouncedQuery}
              selectedIndex={selection.selectedIndex}
              onSelect={selection.setSelectedIndex}
              onOpen={openIndex}
              loading={isInitialLoad}
              stale={search.isFetching && !isInitialLoad}
            />
          }
          inspectorPane={<InspectorPanel group={selectedGroup} query={search.debouncedQuery} />}
        />
      )}
    </div>
  );
}
