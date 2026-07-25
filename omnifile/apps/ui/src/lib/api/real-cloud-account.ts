import { getApiBaseUrl } from "./backend-mode";

/**
 * Cloud-only: apps/api_cloud's session + Drive-connection surface
 * (auth.py's /me + /auth/logout, routes/drive.py's /drive/status +
 * /drive/folder). Desktop's apps/api has none of these -- this module is
 * only ever called when cloud mode is on.
 */

export interface CloudUser {
  id: string;
  email: string;
  name: string | null;
  picture: string | null;
}

export interface DriveConnection {
  connected: boolean;
  folderId?: string | null;
  folderName?: string | null;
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

/** Throws (401) if not signed in -- callers treat that as "signed out",
 * not an error to surface. */
export async function getCloudAccount(): Promise<CloudUser> {
  const response = await fetch(new URL("/me", getApiBaseUrl()), { credentials: "include" });
  return asJson<CloudUser>(response);
}

export async function cloudLogout(): Promise<void> {
  await fetch(new URL("/auth/logout", getApiBaseUrl()), {
    method: "POST",
    credentials: "include",
  });
}

export function cloudLoginUrl(): string {
  return new URL("/auth/google/login", getApiBaseUrl()).toString();
}

export async function getDriveConnection(): Promise<DriveConnection> {
  const response = await fetch(new URL("/drive/status", getApiBaseUrl()), {
    credentials: "include",
  });
  return asJson<DriveConnection>(response);
}

/** Throws with the real server detail message on an invalid/inaccessible
 * link (routes/drive.py's 400s) -- callers show that message directly. */
export async function connectDriveFolder(folderLink: string): Promise<DriveConnection> {
  const response = await fetch(new URL("/drive/folder", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ folderLink }),
    credentials: "include",
  });
  return asJson<DriveConnection>(response);
}
