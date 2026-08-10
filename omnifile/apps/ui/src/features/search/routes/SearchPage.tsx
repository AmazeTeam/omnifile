import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";

import {
  DocumentPreviewDialog,
  type PreviewTarget,
} from "@/components/shared/document-preview-dialog";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { SuggestedQueryChip } from "@/components/shared/suggested-query-chip";
import { Button } from "@/components/ui/button";
import { NoIndexedContentEmptyState } from "@/features/library/components/NoIndexedContentEmptyState";
import { useHasIndexedContent } from "@/features/library/hooks/use-has-indexed-content";
import { useLibrary } from "@/features/library/hooks/use-library";
import { ResultsList, resultRowId } from "@/features/search/components/ResultsList";
import { SearchBar } from "@/features/search/components/SearchBar";
import { SourceTypeTabs } from "@/features/search/components/SourceTypeTabs";
import { useResultSelection } from "@/features/search/hooks/use-result-selection";
import { useSearchResults } from "@/features/search/hooks/use-search-results";
import { groupResultsByFile } from "@/features/search/lib/group-results";
import { runPlatformAction } from "@/lib/platform-action";
import { useRecentSearchesStore } from "@/features/search/state/recent-searches-store";
import { useSearchSessionStore } from "@/features/search/state/search-store";
import { useBackendModeStore } from "@/lib/api/backend-mode";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { useSlashFocus } from "@/lib/hooks/use-slash-focus";
import { platform } from "@/lib/platform";

export function SearchPage() {
  const navigate = useNavigate();
  const query = useSearchSessionStore((s) => s.query);
  const setQuery = useSearchSessionStore((s) => s.setQuery);
  const sourceTypeFilter = useSearchSessionStore((s) => s.sourceTypeFilter);
  const setSourceTypeFilter = useSearchSessionStore((s) => s.setSourceTypeFilter);

  const health = useBackendHealth();
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const { hasContent, isLoading: contentLoading } = useHasIndexedContent();
  const { sources } = useLibrary();
  const search = useSearchResults(query, sourceTypeFilter);
  const recentSearches = useRecentSearchesStore((s) => s.recentSearches);
  const addRecentSearch = useRecentSearchesStore((s) => s.addRecentSearch);
  const removeRecentSearch = useRecentSearchesStore((s) => s.removeRecentSearch);

  const groups = groupResultsByFile(search.data ?? []);
  const selection = useResultSelection(search.debouncedQuery, groups.length);

  // Opening a result lands on the matched passage, highlighted, rather than
  // on page one of the file -- the same thing clicking an Ask citation does.
  // The dialog still offers "Open file" for the real thing.
  const [previewed, setPreviewed] = useState<PreviewTarget | null>(null);

  function openIndex(index: number) {
    const group = groups[index];
    if (!group?.best.path) return;
    // Recorded here, not on every debounced query commit -- a search only
    // earns a spot in "Recent searches" once the user actually acts on a
    // result with it. Recording on every commit meant typing "th" then "the"
    // left both in the list, since each intermediate query had already
    // auto-searched and "committed" on its own.
    addRecentSearch(search.debouncedQuery);
    setPreviewed({
      path: group.best.path,
      pageNumber: group.best.pageNumber,
      jobId: group.best.jobId,
      // Search already has the matched chunk, so the server can locate the
      // passage directly instead of trusting a stored page number.
      text: group.best.text,
      // The Inspector panel used to show these; now that its fields have
      // moved into the preview dialog (docs/DESIGN_PRINCIPLES.md), the
      // dialog needs them passed in rather than looking them up itself.
      indexedAt: group.best.indexedAt,
      sectionTitle: group.best.sectionTitle,
    });
  }

  function revealIndex(index: number) {
    const group = groups[index];
    if (!group) return;
    addRecentSearch(search.debouncedQuery);
    void runPlatformAction(() => platform.revealFile({ path: group.best.path }), "reveal the file");
  }

  useSlashFocus("search-input");

  // Escape cancels the current search, active regardless of where focus is.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      // Escape cancels the current search and returns to the idle state
      // regardless of where focus is -- SearchBar's own Escape handler only
      // fires while the input itself is focused. Layered with the preview
      // dialog rather than racing it: Radix's dismissable layer listens on
      // `document` in the CAPTURE phase and calls event.preventDefault()
      // when it closes itself on Escape, which always runs before this
      // bubble-phase `window` listener -- checking defaultPrevented (not
      // the `previewed` state) is what makes one Escape close only the
      // dialog and a second, separate Escape clear the search. Checking
      // component state instead would race: Radix can synchronously flush
      // its close before this listener runs, so by the time it ran
      // `previewed` could already read as null for the very same keypress
      // that closed the dialog, clearing the query in the same stroke --
      // exactly the bug being fixed here.
      if (event.key === "Escape" && !event.defaultPrevented && query) {
        setQuery("");
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [query, setQuery]);

  // ---- Backend unreachable: input stays visible (disabled), not hidden --
  // Search "disappearing" reads as "the app broke," not "the backend is down".
  if (!health.isLoading && !health.data?.reachable) {
    return (
      <div className="flex h-full flex-col p-6">
        <div className="mx-auto flex w-full max-w-5xl min-h-0 flex-1 flex-col gap-4">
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
      </div>
    );
  }

  // ---- Nothing indexed yet: a real check against Library's own persisted
  // state (useHasIndexedContent), not the old apiClient.listSources() mock
  // -- that was permanently fixture-backed and could never actually be
  // empty, so this state never fired in practice regardless of real
  // indexing state.
  if (!contentLoading && !hasContent) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <NoIndexedContentEmptyState className="max-w-md" />
      </div>
    );
  }

  const indexingSources = cloudModeEnabled ? [] : sources.filter((s) => s.health === "indexing");
  const hasQuery = search.enabled;
  const isInitialLoad = search.isLoading && !search.data;
  const noResults = hasQuery && search.data && search.data.length === 0;

  return (
    <div className="flex h-full flex-col p-6">
      <div className="mx-auto flex w-full max-w-5xl min-h-0 flex-1 flex-col gap-4">
        {/* Search-first row: the toggle sits in the white space beside the
            bar rather than stacked underneath it, so it reads as a filter on
            the search itself, not a second control the eye has to travel to. */}
        <div className="flex items-center gap-3">
          <div className="min-w-0 flex-1">
            <SearchBar
              value={query}
              onValueChange={setQuery}
              onEnter={() => openIndex(selection.selectedIndex)}
              onArrowUp={() => selection.moveSelection(-1)}
              onArrowDown={() => selection.moveSelection(1)}
              onRevealShortcut={() => revealIndex(selection.selectedIndex)}
              activeDescendantId={
                groups.length > 0 ? resultRowId(selection.selectedIndex) : undefined
              }
            />
          </div>
          {/* Stays visible across every query state (loading, error, zero
              results, results) once there's a query -- not nested inside the
              success branch only, which would strand a user who filters into
              a zero-result state with no visible way back to "All". */}
          {hasQuery && (
            <SourceTypeTabs value={sourceTypeFilter} onValueChange={setSourceTypeFilter} />
          )}
        </div>

        {indexingSources.length > 0 && (
          <div
            role="status"
            className="flex items-center gap-2 rounded-md bg-warning/10 px-3 py-1.5 text-xs text-warning"
          >
            <span className="size-1.5 rounded-full bg-current" aria-hidden="true" />
            {indexingSources.length} file source{indexingSources.length > 1 ? "s" : ""} still
            indexing — results may be incomplete.
          </div>
        )}

        {!hasQuery ? (
          <div className="flex flex-1 flex-col items-center justify-center gap-6">
            <EmptyState title="Start typing to search your files" />
            {recentSearches.length > 0 && (
              <div className="w-full max-w-md">
                <h2 className="mb-2 text-center text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                  Recent searches
                </h2>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                  {recentSearches.map((recent, i) => (
                    <SuggestedQueryChip
                      key={recent}
                      query={recent}
                      onClick={() => setQuery(recent)}
                      onRemove={() => removeRecentSearch(recent)}
                      className="animate-in fade-in-0 slide-in-from-bottom-1"
                      style={{ animationDelay: `${i * 40}ms` }}
                    />
                  ))}
                </div>
              </div>
            )}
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
          // One workspace surface (docs/DESIGN_PRINCIPLES.md) -- now a single
          // results pane, not a two-pane split: the Inspector's fields moved
          // into the preview dialog (opened from a card) instead of a
          // permanently-visible side panel with little worth showing at rest.
          <div className="min-h-0 flex-1 overflow-hidden rounded-2xl border border-border bg-card shadow-[var(--shadow-md)]">
            <ResultsList
              groups={groups}
              query={search.debouncedQuery}
              selectedIndex={selection.selectedIndex}
              onSelect={selection.setSelectedIndex}
              onOpen={openIndex}
              onReveal={revealIndex}
              loading={isInitialLoad}
              stale={search.isFetching && !isInitialLoad}
            />
          </div>
        )}
      </div>

      <DocumentPreviewDialog
        key={previewed ? `${previewed.path}-${previewed.pageNumber ?? 1}` : "none"}
        target={previewed}
        onOpenChange={(open) => !open && setPreviewed(null)}
      />
    </div>
  );
}
