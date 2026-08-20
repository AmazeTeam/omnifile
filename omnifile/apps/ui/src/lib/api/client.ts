import type {
  Answer,
  AnswerDelta,
  BackendHealth,
  ChatMessage,
  ChatSummary,
  LibrarySource,
  ScopeItem,
  SearchResult,
  SearchStrategy,
} from "./types";

export interface SearchOptions {
  strategy?: SearchStrategy;
  topK?: number;
  /** "document" | "image", or omitted for unfiltered -- Search screen's
   * All/Documents/Images filter. */
  sourceType?: "document" | "image";
}

export interface AskOptions {
  topK?: number;
  /** Aborts the in-flight request -- Ask's Stop/Esc cancellation. */
  signal?: AbortSignal;
  /** Client-generated (crypto.randomUUID()) -- the same id for every message
   * in one chat, so the backend can fold prior turns into the prompt and
   * persist this exchange under it. Always required: use-ask.ts mints one
   * before the first message of a new chat. */
  chatId: string;
  /** job_ids of files/folders attached to this chat (see attachments-store.ts).
   * Omitted/undefined for the unscoped default: search the whole index. */
  scopeJobIds?: string[];
}

/** Mirrors AnswerService.stream()'s shape in generation/application/answer_service.py. */
export interface StreamedAnswer {
  deltas: AsyncIterable<AnswerDelta>;
  /** Resolves once `deltas` has been fully consumed. */
  answer: Promise<Answer>;
}

/**
 * The one interface feature code should depend on for backend data.
 * Intentionally excludes pause/resume and reindex-on-demand: no backend
 * capability backs them yet (see docs/ENGINEERING_TASKS.md), and adding
 * methods here for endpoints that don't exist would be exactly the kind of
 * guessed shape this boundary exists to avoid.
 *
 * Swap `createMockClient()` for an OpenAPI-generated client without
 * touching any feature component -- they only ever import this interface.
 */
export interface OmniFileApiClient {
  getBackendHealth(): Promise<BackendHealth>;
  listSources(): Promise<LibrarySource[]>;
  indexFolder(path: string): Promise<LibrarySource>;
  search(query: string, opts?: SearchOptions): Promise<SearchResult[]>;
  ask(question: string, opts: AskOptions): Promise<StreamedAnswer>;
  /** Resolves raw filesystem paths (a file/folder picker selection or a
   * drag-and-drop) to their indexed job_ids -- desktop-only, see ScopeItem. */
  resolveScope(paths: string[]): Promise<ScopeItem[]>;
  listChats(): Promise<ChatSummary[]>;
  getChatMessages(chatId: string): Promise<ChatMessage[]>;
  deleteChat(chatId: string): Promise<void>;
}
