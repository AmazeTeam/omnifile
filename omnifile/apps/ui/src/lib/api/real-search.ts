import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";
import type { SearchOptions } from "./client";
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
export async function realSearch(query: string, opts?: SearchOptions): Promise<SearchResult[]> {
  const url = new URL("/search", getApiBaseUrl());
  url.searchParams.set("q", query);
  if (opts?.sourceType) url.searchParams.set("sourceType", opts.sourceType);

  // Mode-dependent: cloud needs the session cookie on this cross-origin
  // request, desktop must not ask for credentials at all (see
  // getFetchCredentials -- "include" against apps/api fails CORS outright).
  const response = await fetch(url, { credentials: getFetchCredentials() });
  if (!response.ok) {
    throw new Error(`Search request failed: ${response.status} ${response.statusText}`);
  }
  return (await response.json()) as SearchResult[];
}
