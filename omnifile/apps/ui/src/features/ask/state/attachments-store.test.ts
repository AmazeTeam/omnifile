import { beforeEach, describe, expect, it, vi } from "vitest";

import { useLibraryStore } from "@/features/library/state/library-store";
import { apiClient } from "@/lib/api";
import { getDocumentCounts, getIndexStatus, startIndexing } from "@/lib/api/real-library";
import { useAttachmentsStore } from "./attachments-store";

vi.mock("@/lib/api/real-library", () => ({
  startIndexing: vi.fn(),
  getIndexStatus: vi.fn(),
  getDocumentCounts: vi.fn(),
}));

const mockedStartIndexing = vi.mocked(startIndexing);
const mockedGetIndexStatus = vi.mocked(getIndexStatus);
const mockedGetDocumentCounts = vi.mocked(getDocumentCounts);

function idleStatus(overrides: Partial<Awaited<ReturnType<typeof getIndexStatus>>> = {}) {
  return {
    counts: {},
    enqueued: 0,
    discoveryDone: true,
    active: false,
    indexedFiles: 0,
    currentFile: null,
    currentStage: null,
    partialFiles: [],
    paused: false,
    failedFiles: [],
    ...overrides,
  };
}

describe("useAttachmentsStore", () => {
  beforeEach(() => {
    useAttachmentsStore.setState({ attachments: [] });
    useLibraryStore.setState({ sources: [], queue: [] });
    vi.restoreAllMocks();
    mockedStartIndexing.mockReset();
    mockedGetIndexStatus.mockReset();
    mockedGetDocumentCounts.mockReset().mockResolvedValue({});
  });

  it("adds a resolving chip immediately, then updates it once resolveScope returns", async () => {
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\report.pdf", name: "report.pdf", isFolder: false, jobIds: ["job-1"], docCount: 1 },
    ]);

    const promise = useAttachmentsStore.getState().addPaths(["C:\\docs\\report.pdf"]);
    expect(useAttachmentsStore.getState().attachments[0].status).toBe("resolving");

    await promise;

    const attachment = useAttachmentsStore.getState().attachments[0];
    expect(attachment.status).toBe("resolved");
    expect(attachment.jobIds).toEqual(["job-1"]);
    expect(attachment.docCount).toBe(1);
  });

  it("does not duplicate an already-attached path", async () => {
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\report.pdf", name: "report.pdf", isFolder: false, jobIds: ["job-1"], docCount: 1 },
    ]);
    await useAttachmentsStore.getState().addPaths(["C:\\docs\\report.pdf"]);
    await useAttachmentsStore.getState().addPaths(["C:\\docs\\report.pdf"]);

    expect(useAttachmentsStore.getState().attachments).toHaveLength(1);
  });

  it("marks a chip as error, with the real message, when resolveScope itself fails", async () => {
    vi.spyOn(apiClient, "resolveScope").mockRejectedValue(new Error("network down"));
    await useAttachmentsStore.getState().addPaths(["C:\\docs\\report.pdf"]);

    const attachment = useAttachmentsStore.getState().attachments[0];
    expect(attachment.status).toBe("error");
    expect(attachment.errorMessage).toBe("network down");
  });

  it("indexAttachment starts indexing, polls until idle, then re-resolves the path", async () => {
    useAttachmentsStore.setState({
      attachments: [
        {
          id: "a1",
          path: "C:\\docs\\new-file.pdf",
          name: "new-file.pdf",
          isFolder: false,
          status: "resolved",
          jobIds: [],
          docCount: 0,
        },
      ],
    });
    mockedStartIndexing.mockResolvedValue(idleStatus({ active: true, discoveryDone: false }));
    mockedGetIndexStatus
      .mockResolvedValueOnce(idleStatus({ active: true, discoveryDone: false }))
      .mockResolvedValueOnce(idleStatus({ active: false, discoveryDone: true }));
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\new-file.pdf", name: "new-file.pdf", isFolder: false, jobIds: ["job-9"], docCount: 1 },
    ]);

    await useAttachmentsStore.getState().indexAttachment("a1");

    expect(mockedStartIndexing).toHaveBeenCalledWith("C:\\docs\\new-file.pdf");
    const attachment = useAttachmentsStore.getState().attachments[0];
    expect(attachment.status).toBe("resolved");
    expect(attachment.jobIds).toEqual(["job-9"]);
    expect(attachment.docCount).toBe(1);

    // Also a real Library source now -- discoverable, removable, re-syncable
    // like anything added through Library itself, no separate tracking. Its
    // count comes from the resolveScope response above, NOT
    // getDocumentCounts: that endpoint matches by folder path-prefix (with
    // a trailing separator appended), which can never match a single
    // file's own exact path -- found live, a fresh file source showed "0
    // documents" despite indexing having genuinely succeeded.
    const librarySources = useLibraryStore.getState().sources;
    expect(librarySources).toHaveLength(1);
    expect(librarySources[0]).toMatchObject({
      path: "C:\\docs\\new-file.pdf",
      displayName: "new-file.pdf",
      isFolder: false,
      health: "up-to-date",
      documentCount: 1,
    });
    expect(mockedGetDocumentCounts).not.toHaveBeenCalled();
  });

  it("indexAttachment marks a genuinely failed file as an error, not silently 'not indexed' again", async () => {
    // Real bug, found live: a run that finished but left this exact path
    // still unindexed (extraction/embedding genuinely failed, not a path-
    // matching mismatch) used to fall through to the same "resolved,
    // docCount 0" state as a file nobody had tried to index yet -- the chip
    // just showed "not indexed" with an Index button again, no hint that an
    // attempt had already happened and failed. Distinguished now via the
    // same failedFiles path-prefix attribution use-library.ts's own poll
    // loop already relies on for Library sources.
    useAttachmentsStore.setState({
      attachments: [
        {
          id: "a1",
          path: "C:\\docs\\corrupt.pdf",
          name: "corrupt.pdf",
          isFolder: false,
          status: "resolved",
          jobIds: [],
          docCount: 0,
        },
      ],
    });
    mockedStartIndexing.mockResolvedValue(idleStatus({ active: true, discoveryDone: false }));
    mockedGetIndexStatus.mockResolvedValueOnce(
      idleStatus({
        active: false,
        discoveryDone: true,
        failedFiles: [
          { path: "C:\\docs\\corrupt.pdf", errorCode: "ERR_EXTRACT_CORRUPT", errorMessage: "Corrupt PDF." },
        ],
      })
    );
    const resolveSpy = vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\corrupt.pdf", name: "corrupt.pdf", isFolder: false, jobIds: [], docCount: 0 },
    ]);

    await useAttachmentsStore.getState().indexAttachment("a1");

    const attachment = useAttachmentsStore.getState().attachments[0];
    expect(attachment.status).toBe("error");
    expect(attachment.errorMessage).toBe("Corrupt PDF.");
    expect(resolveSpy).toHaveBeenCalled(); // still re-checked -- a partial success must still win
  });

  it("indexAttachment does NOT mark a folder as failed when only some of its files failed -- partial success stays 'resolved'", async () => {
    useAttachmentsStore.setState({
      attachments: [
        {
          id: "a1",
          path: "C:\\docs\\batch",
          name: "batch",
          isFolder: true,
          status: "resolved",
          jobIds: [],
          docCount: 0,
        },
      ],
    });
    mockedStartIndexing.mockResolvedValue(idleStatus({ active: true, discoveryDone: false }));
    mockedGetIndexStatus.mockResolvedValueOnce(
      idleStatus({
        active: false,
        discoveryDone: true,
        failedFiles: [{ path: "C:\\docs\\batch\\bad.pdf", errorCode: "ERR_EXTRACT_CORRUPT", errorMessage: "Corrupt." }],
      })
    );
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\batch", name: "batch", isFolder: true, jobIds: ["job-ok"], docCount: 1 },
    ]);

    await useAttachmentsStore.getState().indexAttachment("a1");

    const attachment = useAttachmentsStore.getState().attachments[0];
    expect(attachment.status).toBe("resolved");
    expect(attachment.docCount).toBe(1);
    expect(attachment.jobIds).toEqual(["job-ok"]);
  });

  it("indexAttachment does not misattribute an unrelated failure elsewhere in the index to this attachment", async () => {
    useAttachmentsStore.setState({
      attachments: [
        {
          id: "a1",
          path: "C:\\docs\\new-file.pdf",
          name: "new-file.pdf",
          isFolder: false,
          status: "resolved",
          jobIds: [],
          docCount: 0,
        },
      ],
    });
    mockedStartIndexing.mockResolvedValue(idleStatus({ active: true, discoveryDone: false }));
    mockedGetIndexStatus.mockResolvedValueOnce(
      idleStatus({
        active: false,
        discoveryDone: true,
        // A totally different, older failure sitting in the global list --
        // GET /index/status's failedFiles is every currently-failed job
        // across the whole index, not scoped to this run.
        failedFiles: [{ path: "C:\\other-folder\\unrelated.pdf", errorCode: "ERR_EXTRACT_CORRUPT", errorMessage: "Corrupt." }],
      })
    );
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\new-file.pdf", name: "new-file.pdf", isFolder: false, jobIds: ["job-9"], docCount: 1 },
    ]);

    await useAttachmentsStore.getState().indexAttachment("a1");

    const attachment = useAttachmentsStore.getState().attachments[0];
    expect(attachment.status).toBe("resolved");
    expect(attachment.docCount).toBe(1);
  });

  it("indexAttachment reuses an existing exact-match Library source instead of duplicating it", async () => {
    useLibraryStore.setState({
      sources: [
        { id: "existing-lib-id", path: "C:\\docs\\new-file.pdf", displayName: "new-file.pdf", isFolder: false, health: "up-to-date", documentCount: 0 },
      ],
      queue: [],
    });
    useAttachmentsStore.setState({
      attachments: [
        { id: "a1", path: "C:\\docs\\new-file.pdf", name: "new-file.pdf", isFolder: false, status: "resolved", jobIds: [], docCount: 0 },
      ],
    });
    mockedStartIndexing.mockResolvedValue(idleStatus({ active: true, discoveryDone: false }));
    mockedGetIndexStatus.mockResolvedValueOnce(idleStatus({ active: false, discoveryDone: true }));
    mockedGetDocumentCounts.mockResolvedValue({ "C:\\docs\\new-file.pdf": 1 });
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\new-file.pdf", name: "new-file.pdf", isFolder: false, jobIds: ["job-9"], docCount: 1 },
    ]);

    await useAttachmentsStore.getState().indexAttachment("a1");

    const librarySources = useLibraryStore.getState().sources;
    expect(librarySources).toHaveLength(1); // not duplicated
    expect(librarySources[0].id).toBe("existing-lib-id");
    expect(librarySources[0].health).toBe("up-to-date");
    expect(librarySources[0].documentCount).toBe(1);
  });

  it("indexAttachment doesn't create a duplicate Library entry when an already-tracked folder covers the path", async () => {
    useLibraryStore.setState({
      sources: [
        { id: "folder-id", path: "C:\\docs", displayName: "docs", isFolder: true, health: "up-to-date", documentCount: 3 },
      ],
      queue: [],
    });
    useAttachmentsStore.setState({
      attachments: [
        { id: "a1", path: "C:\\docs\\new-file.pdf", name: "new-file.pdf", isFolder: false, status: "resolved", jobIds: [], docCount: 0 },
      ],
    });
    mockedStartIndexing.mockResolvedValue(idleStatus({ active: true, discoveryDone: false }));
    mockedGetIndexStatus.mockResolvedValueOnce(idleStatus({ active: false, discoveryDone: true }));
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\new-file.pdf", name: "new-file.pdf", isFolder: false, jobIds: ["job-9"], docCount: 1 },
    ]);

    await useAttachmentsStore.getState().indexAttachment("a1");

    const librarySources = useLibraryStore.getState().sources;
    expect(librarySources).toHaveLength(1); // still just the covering folder, no new row
    expect(librarySources[0].id).toBe("folder-id");
    expect(librarySources[0].path).toBe("C:\\docs"); // the folder's own path is untouched
    // getDocumentCounts is only called for a source this action owns -- the
    // covering folder's count is left to Library's own normal refresh.
    expect(mockedGetDocumentCounts).not.toHaveBeenCalled();
  });

  it("indexAttachment uses GET /index/document-counts (folder path-prefix counting) for a folder attachment, not the single-file shortcut", async () => {
    useAttachmentsStore.setState({
      attachments: [
        { id: "a1", path: "C:\\docs\\reports", name: "reports", isFolder: true, status: "resolved", jobIds: [], docCount: 0 },
      ],
    });
    mockedStartIndexing.mockResolvedValue(idleStatus({ active: true, discoveryDone: false }));
    mockedGetIndexStatus.mockResolvedValueOnce(idleStatus({ active: false, discoveryDone: true }));
    // resolveScope's own docCount for a folder is the union job_id count,
    // not necessarily what a real Library folder count would settle on --
    // deliberately different from getDocumentCounts' answer below, so the
    // assertion proves which one indexAttachment actually used.
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\docs\\reports", name: "reports", isFolder: true, jobIds: ["job-1", "job-2"], docCount: 2 },
    ]);
    mockedGetDocumentCounts.mockResolvedValue({ "C:\\docs\\reports": 5 });

    await useAttachmentsStore.getState().indexAttachment("a1");

    expect(mockedGetDocumentCounts).toHaveBeenCalledWith(["C:\\docs\\reports"]);
    const librarySource = useLibraryStore.getState().sources.find((s) => s.path === "C:\\docs\\reports");
    expect(librarySource?.documentCount).toBe(5);
  });

  it("indexAttachment is a no-op for an attachment that's already indexed", async () => {
    useAttachmentsStore.setState({
      attachments: [
        {
          id: "a1",
          path: "C:\\docs\\already.pdf",
          name: "already.pdf",
          isFolder: false,
          status: "resolved",
          jobIds: ["job-1"],
          docCount: 1,
        },
      ],
    });

    await useAttachmentsStore.getState().indexAttachment("a1");

    expect(mockedStartIndexing).not.toHaveBeenCalled();
  });

  it("indexAttachment surfaces a real error (e.g. another run already active) as a failed chip", async () => {
    useAttachmentsStore.setState({
      attachments: [
        {
          id: "a1",
          path: "C:\\docs\\new-file.pdf",
          name: "new-file.pdf",
          isFolder: false,
          status: "resolved",
          jobIds: [],
          docCount: 0,
        },
      ],
    });
    mockedStartIndexing.mockRejectedValue(new Error("An indexing run is already active."));

    await useAttachmentsStore.getState().indexAttachment("a1");

    const attachment = useAttachmentsStore.getState().attachments[0];
    expect(attachment.status).toBe("error");
    expect(attachment.errorMessage).toBe("An indexing run is already active.");
  });

  it("indexAttachment stops polling once the chip has been removed", async () => {
    useAttachmentsStore.setState({
      attachments: [
        {
          id: "a1",
          path: "C:\\docs\\new-file.pdf",
          name: "new-file.pdf",
          isFolder: false,
          status: "resolved",
          jobIds: [],
          docCount: 0,
        },
      ],
    });
    mockedStartIndexing.mockResolvedValue(idleStatus({ active: true, discoveryDone: false }));
    mockedGetIndexStatus.mockImplementation(async () => {
      // Removed mid-poll -- simulates the user clicking the chip's X while
      // indexing is in flight.
      useAttachmentsStore.getState().remove("a1");
      return idleStatus({ active: true, discoveryDone: false });
    });
    const resolveSpy = vi.spyOn(apiClient, "resolveScope");

    await useAttachmentsStore.getState().indexAttachment("a1");

    expect(useAttachmentsStore.getState().attachments).toHaveLength(0);
    expect(resolveSpy).not.toHaveBeenCalled();
  });

  describe("refreshScopes", () => {
    it("returns [] and calls resolveScope for nothing when there are no attachments", async () => {
      const resolveSpy = vi.spyOn(apiClient, "resolveScope");

      const jobIds = await useAttachmentsStore.getState().refreshScopes();

      expect(jobIds).toEqual([]);
      expect(resolveSpy).not.toHaveBeenCalled();
    });

    it("returns the fresh union job_ids and writes them back onto the chips, overriding stale cached ones", async () => {
      useAttachmentsStore.setState({
        attachments: [
          { id: "a1", path: "C:\\a.pdf", name: "a.pdf", isFolder: false, status: "resolved", jobIds: ["stale-1"], docCount: 1 },
          { id: "a2", path: "C:\\b.pdf", name: "b.pdf", isFolder: false, status: "resolved", jobIds: ["stale-2"], docCount: 1 },
        ],
      });
      vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
        { path: "C:\\a.pdf", name: "a.pdf", isFolder: false, jobIds: ["fresh-1"], docCount: 1 },
        { path: "C:\\b.pdf", name: "b.pdf", isFolder: false, jobIds: [], docCount: 0 }, // e.g. removed from the index since it was attached
      ]);

      const jobIds = await useAttachmentsStore.getState().refreshScopes();

      expect(jobIds).toEqual(["fresh-1"]);
      const attachments = useAttachmentsStore.getState().attachments;
      expect(attachments[0].jobIds).toEqual(["fresh-1"]);
      expect(attachments[1].jobIds).toEqual([]);
      expect(attachments[1].docCount).toBe(0);
    });

    it("never touches a chip that's currently indexing -- that transition belongs to indexAttachment's own poll loop", async () => {
      useAttachmentsStore.setState({
        attachments: [
          { id: "a1", path: "C:\\indexing-now.pdf", name: "indexing-now.pdf", isFolder: false, status: "indexing", jobIds: [], docCount: 0 },
        ],
      });
      vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
        { path: "C:\\indexing-now.pdf", name: "indexing-now.pdf", isFolder: false, jobIds: ["job-1"], docCount: 1 },
      ]);

      await useAttachmentsStore.getState().refreshScopes();

      expect(useAttachmentsStore.getState().attachments[0].status).toBe("indexing");
    });

    it("fails closed -- returns [], doesn't throw, doesn't touch the chips -- when resolveScope itself fails", async () => {
      useAttachmentsStore.setState({
        attachments: [
          { id: "a1", path: "C:\\a.pdf", name: "a.pdf", isFolder: false, status: "resolved", jobIds: ["job-1"], docCount: 1 },
        ],
      });
      vi.spyOn(apiClient, "resolveScope").mockRejectedValue(new Error("network down"));

      const jobIds = await useAttachmentsStore.getState().refreshScopes();

      expect(jobIds).toEqual([]);
      expect(useAttachmentsStore.getState().attachments[0].jobIds).toEqual(["job-1"]);
    });
  });
});
