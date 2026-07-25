import { getApiBaseUrl } from "./backend-mode";
import type { SearchResult } from "./types";

/**
 * apps/api/routes/search.py (desktop) and apps/api_cloud/routes/search.py
 * (cloud) both expose this exact same shape -- same request, same response
 * fields -- so this one function serves both; getApiBaseUrl() (backend-
 * mode.ts) is the only thing that decides which backend it's talking to.
 *
 * Hand-written on purpose: not worth an OpenAPI toolchain yet for two
 * routes. Revisit per README.md's swap plan once more routes are real.
 */
export async function realSearch(query: string): Promise<SearchResult[]> {
  const url = new URL("/search", getApiBaseUrl());
  url.searchParams.set("q", query);

  // credentials: "include" -- required for cloud mode (the session cookie
  // must ride along on this cross-origin request, apps/api_cloud's CORS
  // config allows it); a harmless no-op against desktop's cookie-less apps/api.
  const response = await fetch(url, { credentials: "include" });
  if (!response.ok) {
    throw new Error(`Search request failed: ${response.status} ${response.statusText}`);
  }
  return (await response.json()) as SearchResult[];
}
