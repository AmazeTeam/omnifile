import { getApiBaseUrl } from "./backend-mode";

/**
 * apps/api/routes/indexing.py's real surface: start/poll/remove. No "list
 * sources" call here on purpose -- per the approved Library discovery,
 * Source is a frontend-only v1 concept (features/library/state), not
 * something the backend tracks. This module only talks to what's real.
 *
 * Desktop-only: cloud mode's indexing has no folder-path argument and no
 * "sources" list at all (one Drive folder per user, selected in Settings)
 * -- see real-cloud-index.ts and features/library/hooks/use-cloud-index.ts.
 */

export interface IndexStatusFailedFile {
  path: string;
  errorCode: string | null;
  errorMessage: string | null;
}

/** A document that finished indexing but lost some of its images to a failed
 * VLM call. Its text is searchable; those images' content is not. */
export interface IndexStatusPartialFile {
  path: string;
  totalImages: number;
  failedImages: number;
  errorMessage: string | null;
}

export interface IndexStatus {
  counts: Record<string, number>;
  enqueued: number;
  discoveryDone: boolean;
  active: boolean;
  /** Files in the PERMANENT store -- the only trustworthy answer to "is there
   * anything to search?". `counts` reads the transient jobs buffer, which
   * housekeeping prunes, so it reports zero for a fully-indexed corpus. */
  indexedFiles: number;
  /** The file and pipeline stage currently in flight, when active. */
  currentFile: string | null;
  currentStage: string | null;
  partialFiles: IndexStatusPartialFile[];
  /** Admission is closed -- nothing new is being claimed. Independent of
   * `active`: a just-paused run is both, until its in-flight jobs finish. */
  paused: boolean;
  /** Every currently-failed job across the whole index, not scoped to one
   * folder -- there's no backend concept of "this source's" failures
   * (same reason there's no "list sources"). Callers attribute these to a
   * source by path prefix, same as everything else Source-shaped here. */
  failedFiles: IndexStatusFailedFile[];
}

async function asJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `${response.status} ${response.statusText}`
    );
  }
  return (await response.json()) as T;
}

/** Starts an indexing run. Throws (with the real detail message) if one is
 * already active -- the caller's queue is what waits on that. */
export async function startIndexing(path: string): Promise<IndexStatus> {
  const response = await fetch(new URL("/index", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  return asJson<IndexStatus>(response);
}

export async function getIndexStatus(): Promise<IndexStatus> {
  const response = await fetch(new URL("/index/status", getApiBaseUrl()));
  return asJson<IndexStatus>(response);
}

/**
 * Indexed document count per folder, keyed by the exact path string passed in.
 *
 * The backend scopes each count to that folder's own path against the
 * permanent index. `IndexStatus.counts` cannot answer this -- it is one global
 * tally of the transient jobs buffer, which is why every folder used to show
 * the same cumulative running total.
 *
 * One request for all folders, not one per folder: these are rendered together
 * on a screen that is already polling.
 */
export async function getDocumentCounts(paths: string[]): Promise<Record<string, number>> {
  if (paths.length === 0) return {};
  const response = await fetch(new URL("/index/document-counts", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ paths }),
  });
  const body = await asJson<{ counts: Record<string, number> }>(response);
  return body.counts;
}

/** Stops the pipeline claiming NEW work; anything in flight still finishes.
 * Not a stop: no job state changes, so resuming is instant. */
export async function pauseIndexing(): Promise<IndexStatus> {
  const response = await fetch(new URL("/index/pause", getApiBaseUrl()), { method: "POST" });
  return asJson<IndexStatus>(response);
}

export async function resumeIndexing(): Promise<IndexStatus> {
  const response = await fetch(new URL("/index/resume", getApiBaseUrl()), { method: "POST" });
  return asJson<IndexStatus>(response);
}

/** Pipeline tuning knobs. Bounds come from the server alongside the values so
 * the UI never hardcodes a range that can drift from what's enforced. */
export interface IndexingConfig {
  extractWorkers: number;
  imageAnalysisWorkers: number;
  embedWorkers: number;
  storeWorkers: number;
  embedBatchSize: number;
  pollIntervalSeconds: number;
  /** Reported, never settable: changing it invalidates every stored vector. */
  embeddingModel: string;
  maxWorkersPerStage: number;
  maxEmbedBatchSize: number;
}

export async function getIndexingConfig(): Promise<IndexingConfig> {
  const response = await fetch(new URL("/index/config", getApiBaseUrl()));
  return asJson<IndexingConfig>(response);
}

/** Applies to the NEXT run -- thread counts are fixed when the orchestrator
 * spins up. Throws (409) if a run is currently active. */
export async function updateIndexingConfig(
  patch: Partial<Omit<IndexingConfig, "embeddingModel" | "maxWorkersPerStage" | "maxEmbedBatchSize">>
): Promise<IndexingConfig> {
  const response = await fetch(new URL("/index/config", getApiBaseUrl()), {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(patch),
  });
  return asJson<IndexingConfig>(response);
}

export interface RemoveFolderResult {
  deletedCount: number;
  /** True when an active indexing run had to be cancelled to do this. */
  cancelled: boolean;
}

/** ``cancel`` opts into stopping an active indexing run before removing --
 * without it, the backend refuses (409) while any file under this path is
 * still mid-pipeline, since deleting out from under a live worker thread is
 * a real foreign-key race (chunks_buffer_job_id_fkey). See indexing.py.
 *
 * The backend only actually stops anything when there IS in-flight work
 * under this exact path, so passing cancel is safe even for an idle folder
 * -- it never disturbs an unrelated run. */
export async function removeFolder(
  path: string,
  options?: { cancel?: boolean }
): Promise<RemoveFolderResult> {
  const url = new URL("/index", getApiBaseUrl());
  url.searchParams.set("path", path);
  if (options?.cancel) url.searchParams.set("cancel", "true");
  const response = await fetch(url, { method: "DELETE" });
  return asJson<RemoveFolderResult>(response);
}
