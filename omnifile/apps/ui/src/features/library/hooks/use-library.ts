import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";

import {
  beginIndexingSource,
  displayNameOf,
  failuresUnder,
  resolveDocumentCount,
} from "@/features/library/lib/begin-indexing";
import { completedFrom, totalFrom } from "@/features/library/lib/progress";
import { useLibraryStore } from "@/features/library/state/library-store";
import { apiClient } from "@/lib/api";
import type { LibraryPartialFile, LibrarySource } from "@/lib/api";
import {
  getDocumentCounts,
  getIndexStatus,
  removeFolder as realRemoveFolder,
  type IndexStatusPartialFile,
} from "@/lib/api/real-library";
import { notifyTaskComplete } from "@/lib/notifications";
import { NotSupportedError, platform } from "@/lib/platform";

const POLL_INTERVAL_MS = 1500;

/** Same path-prefix attribution as failuresUnder, for documents that finished
 * but lost images. */
function partialsUnder(path: string, partialFiles: IndexStatusPartialFile[]): LibraryPartialFile[] {
  return partialFiles
    .filter((f) => f.path.startsWith(path))
    .map((f) => ({
      path: f.path,
      totalImages: f.totalImages,
      failedImages: f.failedImages,
      reason: f.errorMessage ?? undefined,
    }));
}

/**
 * Seconds remaining, from this run's own observed throughput.
 *
 * Deliberately not shown until 3 files have completed: with one or two
 * samples the estimate swings wildly (a big PDF followed by a small one), and
 * a countdown that jumps from "2 minutes" to "40 minutes" and back is worse
 * than no countdown at all.
 */
function estimateEta(completed: number, total: number, elapsedMs: number): number | undefined {
  if (completed < 3 || total <= completed || elapsedMs <= 0) return undefined;
  const msPerFile = elapsedMs / completed;
  return Math.round(((total - completed) * msPerFile) / 1000);
}

/**
 * Owns the add/monitor/sync/remove workflows. Source is a frontend-only v1
 * concept (see library-store.ts) laid over four real endpoints
 * (start/status/remove, plus /health) -- there is no "list sources" call
 * because nothing on the backend tracks that; this hook's own polling loop
 * is what turns "one global run" into "this specific source looks like
 * it's indexing."
 */
export function useLibrary() {
  const sources = useLibraryStore((s) => s.sources);
  const queue = useLibraryStore((s) => s.queue);
  const upsertSource = useLibraryStore((s) => s.upsertSource);
  const removeSourceFromStore = useLibraryStore((s) => s.removeSource);
  const enqueue = useLibraryStore((s) => s.enqueue);
  const dequeue = useLibraryStore((s) => s.dequeue);

  const activeSource = sources.find((s) => s.health === "indexing");

  /**
   * Re-read every folder's own document count from the backend.
   *
   * One request for all of them, and the backend scopes each count to that
   * folder's path against the permanent index. This replaces reading
   * `status.counts.done`, which is a single global tally of the transient jobs
   * buffer: it gave every folder the same cumulative running total, and went
   * to zero once housekeeping pruned the buffer.
   *
   * Called after anything that can change a count -- a run finishing, a sync,
   * a removal -- and on mount, which is what makes the numbers survive a
   * restart rather than persisting whatever was last written to the store.
   */
  const refreshDocumentCounts = useCallback(async () => {
    const current = useLibraryStore.getState().sources;
    if (current.length === 0) return;
    // Folders and files need different lookups -- see resolveDocumentCount's
    // docstring (GET /index/document-counts matches by path prefix, which
    // can never match a single file's own exact path). Each branch is
    // still one batched request for everything of that kind, same
    // "one request for all of them" principle either way.
    const folders = current.filter((s) => s.isFolder !== false);
    const files = current.filter((s) => s.isFolder === false);
    try {
      if (folders.length > 0) {
        const counts = await getDocumentCounts(folders.map((s) => s.path));
        for (const source of folders) {
          const count = counts[source.path];
          if (count !== undefined && count !== source.documentCount) {
            upsertSource({ ...source, documentCount: count });
          }
        }
      }
      if (files.length > 0) {
        const items = await apiClient.resolveScope(files.map((s) => s.path));
        const byPath = new Map(items.map((item) => [item.path, item]));
        for (const source of files) {
          const count = byPath.get(source.path)?.docCount;
          if (count !== undefined && count !== source.documentCount) {
            upsertSource({ ...source, documentCount: count });
          }
        }
      }
    } catch {
      // A count is decoration next to the folder's real status; failing to
      // refresh it must not surface an error or clear a number that is
      // probably still right.
    }
  }, [upsertSource]);

  // On mount, so a restart shows counts read from the index rather than
  // whatever the persisted store happened to hold.
  useEffect(() => {
    void refreshDocumentCounts();
  }, [refreshDocumentCounts]);

  // A single polite live region for async status changes (Search/Ask's
  // synchronous UI never needed this; Library's background polling does).
  // Only terminal transitions (finished/failed) are announced -- not every
  // intermediate tick -- so it reads as one sentence, not a stream of noise.
  const [announcement, setAnnouncement] = useState("");
  const prevHealthRef = useRef<Record<string, string>>({});
  // Genuinely synchronizing with an external system (the poll loop's async
  // transitions over time), not a value derivable from this render's props
  // -- the render-time-adjustment pattern doesn't fit a per-item diff over
  // a whole list. eslint-disable is deliberate here, not a workaround.
  /* eslint-disable react-hooks/set-state-in-effect */
  useEffect(() => {
    for (const s of sources) {
      const prev = prevHealthRef.current[s.id];
      if (prev && prev !== s.health) {
        if (s.health === "up-to-date") {
          setAnnouncement(
            s.failedCount
              ? `${s.displayName} finished indexing with ${s.failedCount} file${s.failedCount > 1 ? "s" : ""} failed.`
              : `${s.displayName} finished indexing.`
          );
        } else if (s.health === "failed") {
          setAnnouncement(`${s.displayName} failed to index.`);
        }
      }
      prevHealthRef.current[s.id] = s.health;
    }
  }, [sources]);
  /* eslint-enable react-hooks/set-state-in-effect */

  // Thin wrapper: the actual start/queue/fail logic now lives in
  // beginIndexingSource, shared with Ask's "Index this file/folder" action
  // so a source behaves identically regardless of where it was added.
  // Folders only here -- Library itself has no "add a single file" entry
  // point yet. beginIndexingSource re-throws (Ask's indexAttachment needs
  // to know whether a run actually started) -- swallowed here, matching
  // this function's original contract: it already reflected the outcome
  // (queued/failed) onto the source itself, and neither of this function's
  // own callers (sync(), the queue effect below) ever awaited a result.
  async function beginIndexing(path: string, existingId?: string) {
    const existing = existingId ? sources.find((s) => s.id === existingId) : undefined;
    try {
      await beginIndexingSource(path, { existingId, isFolder: existing?.isFolder ?? true });
    } catch {
      // Already reflected onto the source by beginIndexingSource.
    }
  }

  // Queue, not block (Library discovery §10): once nothing is actively
  // indexing, start the next queued folder automatically.
  useEffect(() => {
    if (activeSource || queue.length === 0) return;
    const nextPath = dequeue();
    if (nextPath) void beginIndexing(nextPath);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSource, queue.length]);

  // Poll while a source is actively indexing; stop the moment it isn't.
  useEffect(() => {
    if (!activeSource) return;

    const startedAt = Date.now();

    const interval = setInterval(async () => {
      try {
        const status = await getIndexStatus();
        if (!status.active && status.discoveryDone) {
          const failures = failuresUnder(activeSource.path, status.failedFiles);
          const partials = partialsUnder(activeSource.path, status.partialFiles);
          // Scoped to THIS folder, from the permanent index. `status.counts`
          // is a global tally of the transient jobs buffer -- using it here is
          // what made every folder show the same cumulative total. See
          // resolveDocumentCount's own docstring for why a file source needs
          // a different lookup than a folder one.
          const indexed = await resolveDocumentCount(activeSource);
          upsertSource({
            ...activeSource,
            health: "up-to-date",
            progress: undefined,
            progressDetail: undefined,
            documentCount: indexed,
            lastIndexedAt: new Date().toISOString(),
            failedCount: failures.length || undefined,
            failedFiles: failures.length ? failures : undefined,
            partialFiles: partials.length ? partials : undefined,
          });
          // Indexing a large folder is a walk-away task -- tell the user it
          // finished even if they've switched to another window.
          notifyTaskComplete({
            success: true,
            title: "Indexing complete",
            body: `${activeSource.displayName} · ${indexed.toLocaleString()} document${
              indexed === 1 ? "" : "s"
            }${failures.length ? ` · ${failures.length} failed` : ""}`,
          });
          return;
        }

        // Still running: publish what the pipeline is doing right now. This
        // used to update only on completion, so a long run showed an
        // indeterminate spinner and nothing else for its whole duration.
        const completed = completedFrom(status.counts);
        const total = Math.max(totalFrom(status.counts), status.enqueued, completed);
        upsertSource({
          ...activeSource,
          health: "indexing",
          progress: total > 0 ? completed / total : undefined,
          progressDetail: {
            currentFile: status.currentFile ?? undefined,
            currentStage: status.currentStage ?? undefined,
            completed,
            total,
            // Only once discovery has finished walking: until then `total`
            // is still climbing, so any estimate built on it is fiction.
            etaSeconds: status.discoveryDone
              ? estimateEta(completed, total, Date.now() - startedAt)
              : undefined,
          },
        });
      } catch {
        upsertSource({
          ...activeSource,
          health: "failed",
          errorMessage: "Lost connection to the backend while indexing.",
        });
        notifyTaskComplete({
          success: false,
          title: "Indexing failed",
          body: `${activeSource.displayName} · lost connection to the backend.`,
        });
      }
    }, POLL_INTERVAL_MS);

    return () => clearInterval(interval);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSource?.id]);

  async function addFolder() {
    try {
      const selected = await platform.selectFolder();
      if (!selected) return; // user cancelled the picker

      // Deliberately not started here -- see the "pending" comment on
      // SourceHealth. Picking a folder only adds it to the list; indexing
      // begins on an explicit "Start indexing" click (LibrarySourceRow's
      // onSync, same handler `sync()` already uses below), so there's a real
      // window to change Settings or IndexingControlPanel's config first.
      const id = crypto.randomUUID();
      const displayName = displayNameOf(selected.path);
      upsertSource({ id, path: selected.path, displayName, isFolder: true, health: "pending" });
    } catch (err) {
      if (err instanceof NotSupportedError) {
        toast.error("Can't select a folder here", { description: err.message });
      } else {
        toast.error("Couldn't select a folder", {
          description: err instanceof Error ? err.message : String(err),
        });
      }
    }
  }

  async function sync(source: LibrarySource) {
    if (activeSource) {
      enqueue(source.path);
      upsertSource({ ...source, health: "queued" });
    } else {
      void beginIndexing(source.path, source.id);
    }
  }

  /** Always opts into cancelling: the user has already confirmed a
   * destructive removal in the dialog, and this source's `health` is not a
   * reliable predictor of whether work is actually in flight (it's derived
   * from the backend's global has_active_jobs(), not scoped to this path,
   * so it can read "up-to-date" while this folder still has queued jobs).
   * The backend only stops a run when this exact path really has in-flight
   * work, and reports back whether it did. */
  /** Returns whether the removal succeeded, so the caller can keep its
   * confirmation dialog open (and retryable) on failure instead of closing
   * it as if the folder were gone. */
  async function removeFolder(source: LibrarySource): Promise<boolean> {
    try {
      const result = await realRemoveFolder(source.path, { cancel: true });
      removeSourceFromStore(source.id);
      // The remaining folders' counts are independent of this one, but a
      // removal deletes rows from the same table they are counted from --
      // re-reading is how we prove that, rather than assuming it.
      void refreshDocumentCounts();
      toast.success(
        result.cancelled
          ? `Cancelled indexing and removed ${source.displayName}`
          : `Removed ${source.displayName}`
      );
      return true;
    } catch (err) {
      toast.error("Couldn't remove folder", {
        description: err instanceof Error ? err.message : String(err),
      });
      return false;
    }
  }

  return { sources, addFolder, sync, removeFolder, announcement };
}
