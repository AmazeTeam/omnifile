import type { OmniFileApiClient, SearchOptions, StreamedAnswer } from "./client";
import {
  ASK_ANSWER_WITH_CITATIONS,
  BACKEND_HEALTHY,
  INDEXING_COMPLETED,
  SEARCH_FILTERS,
  SEARCH_RESULTS,
  streamedAnswerDeltas,
} from "./fixtures";
import type {
  Answer,
  AnswerDelta,
  BackendHealth,
  FiltersResponse,
  LibrarySource,
  SearchResult,
} from "./types";

const NETWORK_DELAY_MS = 250;
const wait = (ms = NETWORK_DELAY_MS) => new Promise((resolve) => setTimeout(resolve, ms));

async function* deltaStream(deltas: AnswerDelta[]): AsyncIterable<AnswerDelta> {
  for (const delta of deltas) {
    await wait(30);
    yield delta;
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

      // Re-derive the delta sequence from the resolved answer's text so a
      // caller-supplied override still streams believably.
      const deltas =
        finalAnswer === ASK_ANSWER_WITH_CITATIONS
          ? streamedAnswerDeltas()
          : [{ text: finalAnswer.text }];

      let resolveAnswer!: (answer: Answer) => void;
      const answer = new Promise<Answer>((resolve) => {
        resolveAnswer = resolve;
      });

      async function* run() {
        yield* deltaStream(deltas);
        resolveAnswer(finalAnswer);
      }

      return { deltas: run(), answer };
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
