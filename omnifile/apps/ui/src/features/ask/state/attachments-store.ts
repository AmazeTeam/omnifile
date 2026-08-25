import { create } from "zustand";

import {
  beginIndexingSource,
  failuresUnder,
  findCoveringSource,
  resolveDocumentCount,
} from "@/features/library/lib/begin-indexing";
import { useLibraryStore } from "@/features/library/state/library-store";
import { apiClient } from "@/lib/api";
import { getIndexStatus, startIndexing } from "@/lib/api/real-library";

/** One file/folder the user attached to the chat being composed -- a chip
 * rendered above AskComposer. `jobIds` is what actually gets sent as
 * AskOptions.scopeJobIds; everything else is display-only. */
export interface Attachment {
  /** Client-generated, stable across the resolving -> resolved/error
   * transition -- lets the chip update in place instead of flashing. */
  id: string;
  path: string;
  name: string;
  isFolder: boolean;
  status: "resolving" | "resolved" | "error" | "indexing";
  jobIds: string[];
  docCount: number;
  errorMessage?: string;
}

const INDEX_POLL_INTERVAL_MS = 1500;

function wait(ms: number) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

interface AttachmentsState {
  attachments: Attachment[];
  /** Resolves each path against POST /ask/scope/resolve (see real-scope.ts)
   * and adds one chip per path, in flight state first so the chip appears
   * immediately rather than waiting on the round-trip. Paths already
   * attached (by path string) are skipped, not duplicated. */
  addPaths: (paths: string[]) => Promise<void>;
  /** Starts indexing a "not indexed" attachment (status "resolved" with
   * docCount === 0) via the same real POST /index the Library screen's
   * "Start indexing" button uses, AND registers/updates a real Library
   * source for it (beginIndexingSource, shared with use-library.ts) -- a
   * file or folder indexed from Ask is a normal Library entry from the
   * moment indexing starts, removable/re-syncable/status-visible there like
   * anything added through Library itself, no separate tracking. Skips
   * creating a duplicate entry when an already-tracked folder covers this
   * path (findCoveringSource) -- that folder already represents it.
   * Polls GET /index/status the same way use-library.ts does, then
   * re-resolves this one path so the chip picks up its real jobIds/docCount
   * once done. A no-op if the attachment was removed or already indexed by
   * the time this resolves (e.g. the user double-clicked, or removed the
   * chip mid-index). */
  indexAttachment: (id: string) => Promise<void>;
  /** Re-resolves every current attachment's path against the real index
   * right now and returns the fresh union job_ids -- called by use-ask.ts
   * immediately before every submit, instead of trusting each chip's
   * cached `jobIds`. A chip's cached state can go stale: it's only ever
   * written at attach time or when indexAttachment finishes, so if the
   * underlying file is later re-indexed, removed, or the index is reset by
   * other means, a "ready"-looking chip can silently hold a job_id that no
   * longer matches anything -- found live: Ask refused with "the attached
   * file doesn't contain enough information" for a file whose fresh
   * job_id, queried directly, answered perfectly. Reuses the exact same
   * /ask/scope/resolve call addPaths/indexAttachment already make -- no
   * new mechanism. Fails closed: a resolve error returns [] rather than
   * falling back to the (possibly stale, possibly wrong) cached ids, since
   * an empty scope refuses safely while a wrong one could silently answer
   * from content the user didn't actually attach. Skips attachments
   * currently "indexing" -- that transition belongs to indexAttachment's
   * own in-flight poll loop, not this one-shot refresh. */
  refreshScopes: () => Promise<string[]>;
  remove: (id: string) => void;
  clear: () => void;
}

/**
 * Not keyed by chat id (unlike ask-store's turnsByChat): an attachment set
 * belongs to whatever the user is about to ask next, the same transient
 * scope AskPage's own `draft` question text already has -- see AskPage.tsx.
 * Zustand rather than component state only because the Browse button, the
 * drop zone, and the chip row all need to share it without prop drilling
 * through AskComposer's fairly flat prop list.
 */
export const useAttachmentsStore = create<AttachmentsState>((set, get) => ({
  attachments: [],

  addPaths: async (paths) => {
    const existingPaths = new Set(get().attachments.map((a) => a.path));
    const newPaths = paths.filter((p) => !existingPaths.has(p));
    if (newPaths.length === 0) return;

    const pending: Attachment[] = newPaths.map((path) => ({
      id: crypto.randomUUID(),
      path,
      name: path.split(/[\\/]/).filter(Boolean).pop() ?? path,
      isFolder: false,
      status: "resolving",
      jobIds: [],
      docCount: 0,
    }));
    set((s) => ({ attachments: [...s.attachments, ...pending] }));

    try {
      const items = await apiClient.resolveScope(newPaths);
      const byPath = new Map(items.map((item) => [item.path, item]));
      set((s) => ({
        attachments: s.attachments.map((a) => {
          const resolved = byPath.get(a.path);
          if (!resolved || !pending.some((p) => p.id === a.id)) return a;
          return {
            ...a,
            status: "resolved",
            name: resolved.name,
            isFolder: resolved.isFolder,
            jobIds: resolved.jobIds,
            docCount: resolved.docCount,
          };
        }),
      }));
    } catch (err) {
      const pendingIds = new Set(pending.map((p) => p.id));
      set((s) => ({
        attachments: s.attachments.map((a) =>
          pendingIds.has(a.id)
            ? {
                ...a,
                status: "error",
                errorMessage: err instanceof Error ? err.message : "Couldn't resolve this attachment.",
              }
            : a
        ),
      }));
    }
  },

  indexAttachment: async (id) => {
    const attachment = get().attachments.find((a) => a.id === id);
    if (!attachment || attachment.status !== "resolved" || attachment.docCount > 0) return;

    set((s) => ({
      attachments: s.attachments.map((a) => (a.id === id ? { ...a, status: "indexing" } : a)),
    }));

    try {
      // Own a real Library source for this exact path -- unless an
      // already-tracked folder covers it (an ancestor of `attachment.path`),
      // in which case that folder already represents it and a second entry
      // would just be a confusing duplicate for the same content; its own
      // document count picks up the new file the next time Library reads
      // counts (mount, or an explicit sync), same as any other file added
      // to an already-indexed folder on disk.
      const covering = findCoveringSource(attachment.path);
      const ownsLibraryEntry = !covering || covering.exact;
      if (ownsLibraryEntry) {
        await beginIndexingSource(attachment.path, {
          existingId: covering?.exact ? covering.source.id : undefined,
          isFolder: covering?.exact ? covering.source.isFolder : attachment.isFolder,
        });
      } else {
        await startIndexing(attachment.path);
      }

      // Same convention use-library.ts's polling effect uses: keep checking
      // GET /index/status until the engine goes idle and discovery has
      // finished, then trust the permanent store's own answer (here, a
      // re-resolve of this one path) rather than the transient status
      // response for the final doc count. The last poll's response is kept
      // (not re-fetched) so the failure check below sees exactly what
      // decided the loop was done, not a newer snapshot.
      let finalStatus: Awaited<ReturnType<typeof getIndexStatus>>;
      while (true) {
        // The chip may have been removed while this loop was waiting --
        // stop polling for something nobody is looking at anymore.
        if (!get().attachments.some((a) => a.id === id)) return;
        finalStatus = await getIndexStatus();
        if (!finalStatus.active && finalStatus.discoveryDone) break;
        await wait(INDEX_POLL_INTERVAL_MS);
      }

      const [resolved] = await apiClient.resolveScope([attachment.path]);
      if (!resolved || resolved.docCount === 0) {
        // Not indexed after a run that just finished -- distinguish "this
        // genuinely failed" from "still not indexed" (a bare retry offer,
        // with no explanation, after a run that DID happen) using the same
        // path-prefix attribution use-library.ts's own poll loop already
        // relies on. A folder where every file failed lands here too, same
        // as a single failed file -- some-failed-some-not stays "resolved"
        // below with its real (partial) docCount, matching Library's own
        // partial-success handling, not flattened into an error.
        const failures = failuresUnder(attachment.path, finalStatus.failedFiles);
        if (failures.length > 0) {
          set((s) => ({
            attachments: s.attachments.map((a) =>
              a.id === id
                ? { ...a, status: "error", errorMessage: failures[0].reason }
                : a
            ),
          }));
          return;
        }
      }
      set((s) => ({
        attachments: s.attachments.map((a) =>
          a.id === id && resolved
            ? { ...a, status: "resolved", isFolder: resolved.isFolder, jobIds: resolved.jobIds, docCount: resolved.docCount }
            : a.id === id
              ? { ...a, status: "resolved" } // resolve came back empty -- leave doc count at 0, not stuck "indexing"
              : a
        ),
      }));

      // Mirror the same "done" update use-library.ts's own poll loop makes,
      // so the Library entry reflects reality immediately rather than
      // waiting for the user to visit Library and its poll loop to catch up
      // (it would too, self-healing on next mount -- this just makes it
      // instant). Skipped when covered by an ancestor: that folder's own
      // health/count is left alone here, not force-flipped to "indexing"
      // then back -- Library's normal refresh already reads it correctly.
      if (ownsLibraryEntry) {
        const libSource = useLibraryStore.getState().sources.find((s) => s.path === attachment.path);
        if (libSource && libSource.health !== "up-to-date") {
          // `resolved` (the exact-match /ask/scope/resolve response, just
          // fetched above for the attachment chip) already has a file
          // source's real count -- reuse it instead of a second, identical
          // request. Folders still go through resolveDocumentCount's own
          // GET /index/document-counts path (see its docstring for why the
          // two can't share one lookup).
          const documentCount =
            libSource.isFolder === false
              ? (resolved?.docCount ?? 0)
              : await resolveDocumentCount(libSource);
          useLibraryStore.getState().upsertSource({
            ...libSource,
            health: "up-to-date",
            documentCount,
            lastIndexedAt: new Date().toISOString(),
          });
        }
      }
    } catch (err) {
      set((s) => ({
        attachments: s.attachments.map((a) =>
          a.id === id
            ? {
                ...a,
                status: "error",
                errorMessage:
                  err instanceof Error ? err.message : "Couldn't index this attachment.",
              }
            : a
        ),
      }));
    }
  },

  refreshScopes: async () => {
    const attachments = get().attachments;
    if (attachments.length === 0) return [];

    try {
      const items = await apiClient.resolveScope(attachments.map((a) => a.path));
      const byPath = new Map(items.map((item) => [item.path, item]));
      set((s) => ({
        attachments: s.attachments.map((a) => {
          if (a.status === "indexing") return a; // owned by indexAttachment's own poll loop
          const resolved = byPath.get(a.path);
          if (!resolved) return a;
          return {
            ...a,
            status: "resolved",
            isFolder: resolved.isFolder,
            jobIds: resolved.jobIds,
            docCount: resolved.docCount,
          };
        }),
      }));
      return items.flatMap((item) => item.jobIds);
    } catch {
      return [];
    }
  },

  remove: (id) => set((s) => ({ attachments: s.attachments.filter((a) => a.id !== id) })),

  clear: () => set({ attachments: [] }),
}));
