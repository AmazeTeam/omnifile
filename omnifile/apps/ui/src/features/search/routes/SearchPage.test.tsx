import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { useLibraryStore } from "@/features/library/state/library-store";
import { apiClient } from "@/lib/api";
import { getIndexStatus } from "@/lib/api/real-library";
import {
  BACKEND_HEALTHY,
  BACKEND_UNAVAILABLE,
  INDEXING_COMPLETED,
  NO_SEARCH_RESULTS,
  SEARCH_RESULTS,
} from "@/lib/api/fixtures";

import { SearchPage } from "./SearchPage";

// "Is anything indexed" is answered by the BACKEND now, not by the local
// source list alone -- that list only records folders added through this
// client, so it could never see an index built by the CLI worker or restored
// from elsewhere. Every test therefore has to say what the backend holds.
vi.mock("@/lib/api/real-library", () => ({
  getIndexStatus: vi.fn(),
}));

const mockedGetIndexStatus = vi.mocked(getIndexStatus);

function backendIndexStatus(indexedFiles: number) {
  return {
    counts: {},
    enqueued: 0,
    discoveryDone: true,
    active: false,
    failedFiles: [],
    indexedFiles,
    currentFile: null,
    currentStage: null,
    partialFiles: [],
    paused: false,
  };
}

function renderSearchPage() {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter>
        <SearchPage />
      </MemoryRouter>
    </QueryClientProvider>
  );
}

describe("SearchPage", () => {
  beforeEach(() => {
    vi.spyOn(apiClient, "getBackendHealth").mockResolvedValue(BACKEND_HEALTHY);
    // SearchPage reads "is anything indexed" from useLibraryStore directly
    // (the real, persisted Source state Library itself renders), not a
    // mocked apiClient call -- seed that store the same way, per test.
    useLibraryStore.setState({ sources: INDEXING_COMPLETED, queue: [] });
    mockedGetIndexStatus.mockResolvedValue(backendIndexStatus(12));
    // apiClient.search now hits a real endpoint in production (real-search.ts) --
    // give every test a safe default so forgetting to spy on it doesn't silently
    // attempt a real network call; individual tests override this as needed.
    vi.spyOn(apiClient, "search").mockResolvedValue(SEARCH_RESULTS);
  });

  afterEach(() => {
    vi.restoreAllMocks();
    useLibraryStore.setState({ sources: [], queue: [] });
  });

  it("shows the real empty state (with a real Add Folder action) when nothing is indexed yet", async () => {
    // Empty on BOTH sides: no locally-added folders and nothing in the
    // backend's permanent store. Either one alone means "not empty".
    useLibraryStore.setState({ sources: [], queue: [] });
    mockedGetIndexStatus.mockResolvedValue(backendIndexStatus(0));

    renderSearchPage();

    expect(await screen.findByText("No documents indexed yet")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Add Folder" })).toBeInTheDocument();
    expect(screen.queryByRole("combobox")).not.toBeInTheDocument();
  });

  it("does not claim the index is empty when the backend has files but no folder was added here", async () => {
    // The exact production bug: indexing via the CLI worker (the documented
    // route in browser mode, which has no folder picker) leaves the local
    // source list empty, and Search used to report "No documents indexed yet"
    // while the backend happily returned results underneath it.
    useLibraryStore.setState({ sources: [], queue: [] });
    mockedGetIndexStatus.mockResolvedValue(backendIndexStatus(7));

    renderSearchPage();

    expect(await screen.findByRole("combobox")).toBeInTheDocument();
    expect(screen.queryByText("No documents indexed yet")).not.toBeInTheDocument();
  });

  it("shows a disabled search field when the backend is unreachable", async () => {
    vi.spyOn(apiClient, "getBackendHealth").mockResolvedValue(BACKEND_UNAVAILABLE);

    renderSearchPage();

    expect(await screen.findByText("Backend unavailable")).toBeInTheDocument();
    expect(screen.getByRole("combobox")).toBeDisabled();
  });

  it("shows the idle prompt before a query is entered", async () => {
    renderSearchPage();
    expect(await screen.findByText("Start typing to search your files")).toBeInTheDocument();
  });

  it("pivots to Ask when a search returns no results", async () => {
    vi.spyOn(apiClient, "search").mockResolvedValue(NO_SEARCH_RESULTS);
    const user = userEvent.setup();

    renderSearchPage();
    const input = await screen.findByRole("combobox");
    await user.type(input, "something nobody indexed");

    expect(
      await screen.findByText("No matching documents found.", {}, { timeout: 3000 })
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ask OmniFile" })).toBeInTheDocument();
  });

  it("renders grouped results and lets keyboard selection move through them", async () => {
    const user = userEvent.setup();

    renderSearchPage();
    const input = await screen.findByRole("combobox");
    await user.type(input, "vendor renewal");

    // Two files in the fixture set (one has two chunks, grouped into one row).
    const options = await screen.findAllByRole("option", {}, { timeout: 3000 });
    expect(options).toHaveLength(2);
    expect(options[0]).toHaveAttribute("aria-selected", "true");

    // fireEvent, not userEvent, here: the resizable-panel handle that
    // mounts once results appear is a tabIndex=0 element, and in this test
    // environment it ends up holding document.activeElement by the time
    // results settle -- userEvent's realistic focus simulation follows
    // that and never lands the keypress on `input`. Dispatching directly
    // to `input` tests what this test actually cares about (the input's
    // keydown handler), independent of that environment-specific focus
    // quirk. Whether real browser usage has the same quirk is a separate,
    // live question -- see ARCHITECTURE.md.
    fireEvent.keyDown(input, { key: "ArrowDown" });
    await waitFor(() => expect(options[1]).toHaveAttribute("aria-selected", "true"));
    expect(options[0]).toHaveAttribute("aria-selected", "false");
  });

  it("surfaces the indexing banner without blocking search", async () => {
    useLibraryStore.setState({
      sources: [{ id: "s1", path: "C:\\A", displayName: "A", health: "indexing", progress: 0.5 }],
      queue: [],
    });

    renderSearchPage();

    expect(
      await screen.findByText(/still indexing — results may be incomplete/)
    ).toBeInTheDocument();
    // The search field itself must stay usable.
    expect(screen.getByRole("combobox")).toBeEnabled();
  });
});
