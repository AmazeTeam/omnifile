import { useLibraryStore } from "@/features/library/state/library-store";
import { apiClient } from "@/lib/api";
import { getDocumentCounts, startIndexing } from "@/lib/api/real-library";
import type { IndexStatusFailedFile } from "@/lib/api/real-library";
import type { LibraryFailedFile, LibrarySource } from "@/lib/api";

/**
 * The one place a Library-tracked path is turned into a display name --
 * used both by use-library.ts's own flows and by Ask's "Index this file/
 * folder" action (attachments-store.ts), so a source looks identical
 * regardless of where it was added.
 */
export function displayNameOf(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path;
}

function normalizeForComparison(path: string): string {
  return path.replace(/\//g, "\\").toLowerCase().replace(/\\+$/, "");
}

export interface CoveringSource {
  source: LibrarySource;
  /** True when `source.path` IS the queried path (re-indexing something
   * already tracked exactly). False when the queried path is a file or
   * subfolder somewhere inside `source`'s own folder -- already
   * represented there, nothing new to create. */
  exact: boolean;
}

/**
 * Does an existing Library source already represent `path` -- either
 * exactly, or as an ancestor folder that already covers it?
 *
 * Library has no folder hierarchy (sources are a flat list, see
 * library-store.ts) -- this is what lets a file indexed from Ask still
 * "show under its original folder" when that folder happens to already be
 * tracked, without needing to build one: the ancestor's own document count
 * already includes every file under its path via the backend's existing
 * path-prefix counting (GET /index/document-counts), so nothing further is
 * required once the new file is actually indexed.
 */
export function findCoveringSource(path: string): CoveringSource | undefined {
  const target = normalizeForComparison(path);
  const sources = useLibraryStore.getState().sources;

  const exact = sources.find((s) => normalizeForComparison(s.path) === target);
  if (exact) return { source: exact, exact: true };

  const ancestor = sources.find((s) => target.startsWith(normalizeForComparison(s.path) + "\\"));
  return ancestor ? { source: ancestor, exact: false } : undefined;
}

/**
 * GET /index/status's `failedFiles` is every currently-failed job across
 * the WHOLE index, not scoped to one folder or file -- there's no backend
 * concept of "this run's" failures. Attribute by path prefix, the same way
 * a Library source's own document count already does (GET /index/document-
 * counts). Shared by use-library.ts's poll loop and Ask's indexAttachment,
 * so a failure at the end of a run is never silently indistinguishable
 * from "never indexed" in either place.
 */
export function failuresUnder(
  path: string,
  failedFiles: IndexStatusFailedFile[]
): LibraryFailedFile[] {
  return failedFiles
    .filter((f) => f.path.startsWith(path))
    .map((f) => ({ path: f.path, reason: f.errorMessage ?? f.errorCode ?? "Unknown error" }));
}

/**
 * Starts indexing `path` via the real pipeline (POST /index) and
 * registers/updates the matching Library source in the same store Library
 * itself reads from -- the one place both Library's own "Add Folder" ->
 * "Start indexing" flow and Ask's "Index this file/folder" action start a
 * run from, so a source behaves identically no matter where it was added:
 * same shape, same remove/re-sync/status actions, no separate tracking.
 *
 * Mirrors the "another run is already active -> queue, don't fail" handling
 * Library's own flow already relies on (see use-library.ts's original
 * beginIndexing, now a thin wrapper over this that swallows the error --
 * its own callers never awaited a result). Re-throws after updating the
 * Library source either way (queued or failed): Ask's indexAttachment DOES
 * need to know whether a real run actually started, so it knows whether to
 * enter its own poll loop or stop -- swallowing the error here unconditionally
 * would leave it polling for a run that never happened.
 */
export async function beginIndexingSource(
  path: string,
  options: { existingId?: string; isFolder?: boolean } = {}
): Promise<void> {
  const { upsertSource, enqueue } = useLibraryStore.getState();
  const id = options.existingId ?? crypto.randomUUID();
  const displayName = displayNameOf(path);
  upsertSource({ id, path, displayName, isFolder: options.isFolder, health: "indexing" });

  try {
    await startIndexing(path);
  } catch (err) {
    // Real bug, found live while writing this module's tests: the backend's
    // actual 409 detail is "An indexing run is already active."
    // (apps/api/routes/indexing.py) -- the substring this used to check for
    // ("already running") never appears in it, so this queueing path has
    // silently never fired; every busy-conflict fell through to "failed"
    // instead. Matches the real message now.
    if (err instanceof Error && err.message.toLowerCase().includes("already active")) {
      enqueue(path);
      upsertSource({ id, path, displayName, isFolder: options.isFolder, health: "queued" });
    } else {
      upsertSource({
        id,
        path,
        displayName,
        isFolder: options.isFolder,
        health: "failed",
        errorMessage: err instanceof Error ? err.message : "Couldn't start indexing.",
      });
    }
    throw err;
  }
}

/**
 * The real, current document count for a Library source, once indexing
 * has finished -- shared by use-library.ts's own poll loop and Ask's
 * indexAttachment completion step, so both compute it the same (correct)
 * way.
 *
 * GET /index/document-counts (`getDocumentCounts`) matches by path
 * PREFIX, with a trailing separator appended (normalize_folder_prefix on
 * the backend) -- exactly right for a folder, but it can never match a
 * single FILE's own exact path: the query string ends up longer than the
 * stored one, so the count silently comes back 0. Found live: a
 * freshly-indexed file source showed "0 documents" despite indexing
 * having genuinely succeeded. A file's count is trivially 0 or 1, and
 * POST /ask/scope/resolve's exact-match lookup (the same one Ask already
 * uses to resolve an attachment) has the real answer -- no second,
 * prefix-shaped endpoint needed for that case.
 */
export async function resolveDocumentCount(
  source: Pick<LibrarySource, "path" | "isFolder" | "documentCount">
): Promise<number> {
  const fallback = source.documentCount ?? 0;
  if (source.isFolder === false) {
    return apiClient
      .resolveScope([source.path])
      .then((items) => items[0]?.docCount ?? fallback)
      .catch(() => fallback);
  }
  return getDocumentCounts([source.path])
    .then((counts) => counts[source.path] ?? fallback)
    .catch(() => fallback);
}
