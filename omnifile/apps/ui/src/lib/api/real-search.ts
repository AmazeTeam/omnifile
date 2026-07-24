import type { SearchResult } from "./types";

/**
 * The one real endpoint apps/api exposes today (GET /search --
 * apps/api/routes/search.py). Wired in via mock-client.ts's existing
 * `search` override seam rather than a new client class, so Ask/Library
 * keep working against fixtures until their own endpoints exist -- see
 * index.ts for how this plugs in.
 *
 * Hand-written on purpose: apps/api has exactly one real route, so
 * generating a full OpenAPI client for it isn't worth the tooling yet.
 * Revisit per README.md's swap plan once more routes are real.
 */
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export async function realSearch(query: string): Promise<SearchResult[]> {
  const url = new URL("/search", API_BASE_URL);
  url.searchParams.set("q", query);

  const response = await fetch(url);
  if (!response.ok) {
    throw new Error(`Search request failed: ${response.status} ${response.statusText}`);
  }
  return (await response.json()) as SearchResult[];
}
