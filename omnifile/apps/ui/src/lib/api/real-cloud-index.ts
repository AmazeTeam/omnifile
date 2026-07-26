import { getApiBaseUrl } from "./backend-mode";

/**
 * Cloud-only: apps/api_cloud's routes/index.py. No folder-path argument
 * (unlike desktop's real-library.ts) -- cloud indexing always targets
 * whichever single folder was connected via real-cloud-account.ts's
 * connectDriveFolder(), server-side. Same {counts, enqueued, discoveryDone,
 * active} shape as desktop's IndexStatus, plus filesDownloaded on the
 * initial POST /index response.
 */

export interface CloudIndexStatus {
  counts: Record<string, number>;
  enqueued: number;
  discoveryDone: boolean;
  active: boolean;
  filesDownloaded?: number;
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

/** Throws (400) if no folder is connected yet, or (409) if a run is already
 * active -- callers surface the real detail message either way. */
export async function startCloudIndex(): Promise<CloudIndexStatus> {
  const response = await fetch(new URL("/index", getApiBaseUrl()), {
    method: "POST",
    credentials: "include",
  });
  return asJson<CloudIndexStatus>(response);
}

export async function getCloudIndexStatus(): Promise<CloudIndexStatus> {
  const response = await fetch(new URL("/index/status", getApiBaseUrl()), {
    credentials: "include",
  });
  return asJson<CloudIndexStatus>(response);
}

/** Stops the active run, if any -- a safe no-op otherwise. Drains rather
 * than kills: an in-flight VLM call finishes before this resolves, so it
 * can take a few seconds under real image indexing load. */
export async function cancelCloudIndex(): Promise<CloudIndexStatus> {
  const response = await fetch(new URL("/index/cancel", getApiBaseUrl()), {
    method: "POST",
    credentials: "include",
  });
  return asJson<CloudIndexStatus>(response);
}
