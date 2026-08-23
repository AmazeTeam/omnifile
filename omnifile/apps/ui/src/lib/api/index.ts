import type { OmniFileApiClient } from "./client";
import { deleteChat, getChatMessages, listChats } from "./real-chats";
import { createMockClient } from "./mock-client";
import { realAsk } from "./real-ask";
import { realGetBackendHealth } from "./real-health";
import { realResolveScope } from "./real-scope";
import { realSearch, realSearchFilters } from "./real-search";

export * from "./types";
export * from "./client";
export * from "./fixtures";

/**
 * The single client instance feature code should import.
 *
 * `search`, `ask`, `getBackendHealth`, and the three chat methods are real.
 * `getBackendHealth` moved off the mock last -- until now, stopping the real
 * backend had no visible effect anywhere in the app, since nothing checked
 * it. `listSources` and `indexFolder` stay fixture-backed on purpose:
 * Library never calls them at all (Source is a frontend-only concept, see
 * the Library UX & IA doc), so there's no real endpoint shaped like this
 * interface expects.
 */
export const apiClient: OmniFileApiClient = {
  ...createMockClient({ search: realSearch }),
  getSearchFilters: realSearchFilters,
  ask: realAsk,
  resolveScope: realResolveScope,
  getBackendHealth: realGetBackendHealth,
  listChats,
  getChatMessages,
  deleteChat,
};
