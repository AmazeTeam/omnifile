import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";
import type { ScopeItem } from "./types";

/**
 * apps/api/routes/ask.py's POST /ask/scope/resolve -- desktop-only (no cloud
 * counterpart, see that route's docstring). Turns raw filesystem paths from
 * a drag-and-drop or the native file/folder picker into the job_ids
 * AskOptions.scopeJobIds expects.
 */
export async function realResolveScope(paths: string[]): Promise<ScopeItem[]> {
  if (paths.length === 0) return [];

  const response = await fetch(new URL("/ask/scope/resolve", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ paths }),
    credentials: getFetchCredentials(),
  });

  if (!response.ok) {
    throw new Error(`Resolving attached files failed: ${response.status} ${response.statusText}`);
  }

  const data = (await response.json()) as { items: ScopeItem[] };
  return data.items;
}
