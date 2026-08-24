import type { OmniFileApiClient, SearchOptions, StreamedAnswer } from "./client";
import {
  ASK_ANSWER_WITH_CITATIONS,
  BACKEND_HEALTHY,
  INDEXING_COMPLETED,
  SEARCH_FILTERS,
  SEARCH_RESULTS,
  streamedAnswerDeltas,
  streamedSearchToolActivity,
} from "./fixtures";
import type {
  Answer,
  AskStreamEvent,
  BackendHealth,
  FiltersResponse,
  LibrarySource,
  SearchResult,
} from "./types";

const NETWORK_DELAY_MS = 250;
const wait = (ms = NETWORK_DELAY_MS) => new Promise((resolve) => setTimeout(resolve, ms));

async function* eventStream(events: AskStreamEvent[]): AsyncIterable<AskStreamEvent> {
  for (const event of events) {
    // A tool call/result reads as a real step, not a token -- longer pause
    // than the per-word delta delay below so the running state is visible
    // rather than flashing past.
    await wait(event.kind === "delta" ? 30 : 500);
    yield event;
  }
}

interface MockClientOverrides {
  getBackendHealth?: () => Promise<BackendHealth>;
  listSources?: () => Promise<LibrarySource[]>;
  search?: (query: string, opts?: SearchOptions) => Promise<SearchResult[]>;
  getSearchFilters?: () => Promise<FiltersResponse>;
  askAnswer?: () => Promise<Answer>;
}

/**
 * A fixture-backed client for developing UI before `apps/api` exists.
 * Defaults to the "happy path" fixtures; pass overrides to force a specific
 * scenario (loading states still play out via the artificial delay either
 * way) -- e.g. `createMockClient({ search: async () => NO_SEARCH_RESULTS })`.
 */
export function createMockClient(overrides: MockClientOverrides = {}): OmniFileApiClient {
  return {
    async getBackendHealth() {
      await wait();
      return overrides.getBackendHealth ? overrides.getBackendHealth() : BACKEND_HEALTHY;
    },

    async listSources() {
      await wait();
      return overrides.listSources ? overrides.listSources() : INDEXING_COMPLETED;
    },

    async indexFolder(path: string) {
      await wait(600);
      return {
        id: `src_${Date.now()}`,
        path,
        displayName: path.split(/[\\/]/).filter(Boolean).pop() ?? path,
        health: "queued" as const,
      };
    },

    async search(query: string, opts?: SearchOptions) {
      await wait();
      return overrides.search ? overrides.search(query, opts) : SEARCH_RESULTS;
    },

    async getSearchFilters() {
      await wait();
      return overrides.getSearchFilters ? overrides.getSearchFilters() : SEARCH_FILTERS;
    },

    async ask(_question: string): Promise<StreamedAnswer> {
      const finalAnswer = overrides.askAnswer
        ? await overrides.askAnswer()
        : ASK_ANSWER_WITH_CITATIONS;

      // Re-derive the event sequence from the resolved answer's text so a
      // caller-supplied override still streams believably. The default
      // fixture also demonstrates a live tool call/result -- see
      // ToolActivityRow.tsx -- since that's the scenario with citations,
      // i.e. the one where search actually ran.
      const isDefault = finalAnswer === ASK_ANSWER_WITH_CITATIONS;
      const events: AskStreamEvent[] = [
        ...(isDefault ? streamedSearchToolActivity() : []),
        ...(isDefault ? streamedAnswerDeltas() : [{ text: finalAnswer.text }]).map(
          (d): AskStreamEvent => ({ kind: "delta", ...d })
        ),
      ];

      let resolveAnswer!: (answer: Answer) => void;
      const answer = new Promise<Answer>((resolve) => {
        resolveAnswer = resolve;
      });

      async function* run() {
        yield* eventStream(events);
        resolveAnswer(finalAnswer);
      }

      return { events: run(), answer };
    },

    // No chat fixtures -- these three are always overridden by the real
    // implementations in index.ts (chats need real persistence to be
    // meaningful at all), same treatment ask/getBackendHealth already get.
    // Stubbed here only so this object satisfies OmniFileApiClient's type.
    async listChats() {
      await wait();
      return [];
    },

    async getChatMessages() {
      await wait();
      return [];
    },

    async deleteChat() {
      await wait();
    },

    // Always overridden by the real implementation in index.ts -- desktop
    // only, needs a real filesystem/backend to resolve anything meaningful.
    async resolveScope() {
      await wait();
      return [];
    },
  };
}
