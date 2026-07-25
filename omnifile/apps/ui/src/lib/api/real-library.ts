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

export interface IndexStatus {
  counts: Record<string, number>;
  enqueued: number;
  discoveryDone: boolean;
  active: boolean;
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

export async function removeFolder(path: string): Promise<{ deletedCount: number }> {
  const url = new URL("/index", getApiBaseUrl());
  url.searchParams.set("path", path);
  const response = await fetch(url, { method: "DELETE" });
  return asJson<{ deletedCount: number }>(response);
}
