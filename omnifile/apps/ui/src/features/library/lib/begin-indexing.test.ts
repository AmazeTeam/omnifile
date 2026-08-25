import { beforeEach, describe, expect, it, vi } from "vitest";

import { useLibraryStore } from "@/features/library/state/library-store";
import { apiClient } from "@/lib/api";
import { getDocumentCounts, startIndexing } from "@/lib/api/real-library";
import { beginIndexingSource, findCoveringSource, resolveDocumentCount } from "./begin-indexing";

vi.mock("@/lib/api/real-library", () => ({
  startIndexing: vi.fn(),
  getDocumentCounts: vi.fn(),
}));

const mockedStartIndexing = vi.mocked(startIndexing);
const mockedGetDocumentCounts = vi.mocked(getDocumentCounts);

describe("findCoveringSource", () => {
  beforeEach(() => {
    useLibraryStore.setState({ sources: [], queue: [] });
  });

  it("returns undefined when nothing in the store relates to the path", () => {
    useLibraryStore.setState({
      sources: [{ id: "1", path: "C:\\Other", displayName: "Other", isFolder: true, health: "up-to-date" }],
      queue: [],
    });
    expect(findCoveringSource("C:\\Docs\\report.pdf")).toBeUndefined();
  });

  it("finds an exact match", () => {
    useLibraryStore.setState({
      sources: [{ id: "1", path: "C:\\Docs\\report.pdf", displayName: "report.pdf", isFolder: false, health: "up-to-date" }],
      queue: [],
    });
    const result = findCoveringSource("C:\\Docs\\report.pdf");
    expect(result?.exact).toBe(true);
    expect(result?.source.id).toBe("1");
  });

  it("finds an ancestor folder that covers a nested file", () => {
    useLibraryStore.setState({
      sources: [{ id: "1", path: "C:\\Docs", displayName: "Docs", isFolder: true, health: "up-to-date" }],
      queue: [],
    });
    const result = findCoveringSource("C:\\Docs\\Reports\\q3.pdf");
    expect(result?.exact).toBe(false);
    expect(result?.source.id).toBe("1");
  });

  it("does not treat a sibling folder with a similar name prefix as covering", () => {
    // "C:\Docs" must not match "C:\Docs-Archive\..." -- string startsWith
    // alone would wrongly match here without the trailing separator check.
    useLibraryStore.setState({
      sources: [{ id: "1", path: "C:\\Docs", displayName: "Docs", isFolder: true, health: "up-to-date" }],
      queue: [],
    });
    expect(findCoveringSource("C:\\Docs-Archive\\old.pdf")).toBeUndefined();
  });

  it("is case- and separator-insensitive (Windows paths)", () => {
    useLibraryStore.setState({
      sources: [{ id: "1", path: "c:/docs", displayName: "docs", isFolder: true, health: "up-to-date" }],
      queue: [],
    });
    const result = findCoveringSource("C:\\DOCS\\Report.pdf");
    expect(result?.exact).toBe(false);
    expect(result?.source.id).toBe("1");
  });
});

describe("beginIndexingSource", () => {
  beforeEach(() => {
    useLibraryStore.setState({ sources: [], queue: [] });
    mockedStartIndexing.mockReset();
  });

  it("registers the source as indexing immediately, then calls the real POST /index", async () => {
    mockedStartIndexing.mockResolvedValue({
      counts: {}, enqueued: 0, discoveryDone: false, active: true, indexedFiles: 0,
      currentFile: null, currentStage: null, partialFiles: [], paused: false, failedFiles: [],
    });

    await beginIndexingSource("C:\\Docs", { isFolder: true });

    expect(mockedStartIndexing).toHaveBeenCalledWith("C:\\Docs");
    const source = useLibraryStore.getState().sources[0];
    expect(source.path).toBe("C:\\Docs");
    expect(source.isFolder).toBe(true);
    expect(source.health).toBe("indexing");
  });

  it("reuses existingId instead of minting a new source", async () => {
    mockedStartIndexing.mockResolvedValue({
      counts: {}, enqueued: 0, discoveryDone: false, active: true, indexedFiles: 0,
      currentFile: null, currentStage: null, partialFiles: [], paused: false, failedFiles: [],
    });

    await beginIndexingSource("C:\\Docs", { existingId: "my-id", isFolder: true });

    expect(useLibraryStore.getState().sources[0].id).toBe("my-id");
  });

  it("queues (doesn't fail) and re-throws when another run is already active", async () => {
    mockedStartIndexing.mockRejectedValue(new Error("An indexing run is already active."));

    await expect(beginIndexingSource("C:\\Docs", { isFolder: true })).rejects.toThrow(
      "An indexing run is already active."
    );

    const source = useLibraryStore.getState().sources[0];
    expect(source.health).toBe("queued");
    expect(useLibraryStore.getState().queue).toContain("C:\\Docs");
  });

  it("marks the source failed and re-throws on any other error", async () => {
    mockedStartIndexing.mockRejectedValue(new Error("Disk not found."));

    await expect(beginIndexingSource("C:\\Docs", { isFolder: true })).rejects.toThrow("Disk not found.");

    const source = useLibraryStore.getState().sources[0];
    expect(source.health).toBe("failed");
    expect(source.errorMessage).toBe("Disk not found.");
  });
});

describe("resolveDocumentCount", () => {
  beforeEach(() => {
    mockedGetDocumentCounts.mockReset();
    vi.restoreAllMocks();
  });

  it("uses GET /index/document-counts (path-prefix) for a folder", async () => {
    mockedGetDocumentCounts.mockResolvedValue({ "C:\\Docs": 5 });

    const count = await resolveDocumentCount({ path: "C:\\Docs", isFolder: true, documentCount: 0 });

    expect(count).toBe(5);
    expect(mockedGetDocumentCounts).toHaveBeenCalledWith(["C:\\Docs"]);
  });

  it("uses the exact-match /ask/scope/resolve for a file, not GET /index/document-counts", async () => {
    // Regression guard for a real bug, found live: GET /index/document-counts
    // matches by path prefix with a trailing separator appended, which can
    // never match a single file's own exact path -- a freshly-indexed file
    // source showed "0 documents" until this was fixed.
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\Docs\\report.pdf", name: "report.pdf", isFolder: false, jobIds: ["job-1"], docCount: 1 },
    ]);

    const count = await resolveDocumentCount({
      path: "C:\\Docs\\report.pdf",
      isFolder: false,
      documentCount: 0,
    });

    expect(count).toBe(1);
    expect(mockedGetDocumentCounts).not.toHaveBeenCalled();
  });

  it("falls back to the source's previous documentCount when the lookup fails, for both kinds", async () => {
    mockedGetDocumentCounts.mockRejectedValue(new Error("network down"));
    const folderCount = await resolveDocumentCount({ path: "C:\\Docs", isFolder: true, documentCount: 7 });
    expect(folderCount).toBe(7);

    vi.spyOn(apiClient, "resolveScope").mockRejectedValue(new Error("network down"));
    const fileCount = await resolveDocumentCount({ path: "C:\\a.pdf", isFolder: false, documentCount: 1 });
    expect(fileCount).toBe(1);
  });
});
