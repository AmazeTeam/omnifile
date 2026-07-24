import type { OmniFileApiClient } from "./client";
import { createMockClient } from "./mock-client";
import { realAsk } from "./real-ask";
import { realSearch } from "./real-search";

export * from "./types";
export * from "./client";
export * from "./fixtures";

/**
 * The single client instance feature code should import.
 *
 * `search` and `ask` are real -- apps/api/routes/search.py and routes/ask.py
 * both exist and are wired up (see real-search.ts / real-ask.ts). `ask` is
 * overridden by direct spread rather than mock-client.ts's override seam:
 * that seam's `askAnswer` only replaces the final Answer, not the whole
 * streaming method, which a real network call needs. Library and
 * backend-health are still fixture-backed -- no endpoint exists for either
 * yet. Each method becomes real independently as its own endpoint lands,
 * per README.md's swap plan.
 */
export const apiClient: OmniFileApiClient = {
  ...createMockClient({ search: realSearch }),
  ask: realAsk,
};
