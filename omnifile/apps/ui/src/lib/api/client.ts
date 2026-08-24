import type {
  Answer,
  AskStreamEvent,
  BackendHealth,
  ChatMessage,
  ChatSummary,
  FilterClause,
  FiltersResponse,
  LibrarySource,
  ScopeItem,
  SearchResult,
  SearchStrategy,
} from "./types";

export interface SearchOptions {
  strategy?: SearchStrategy;
  topK?: number;
  /** Search's extensible filter system -- one clause per active criterion
   * (file type, size, dates, folder, ...). See GET /search/filters
   * (`getSearchFilters()` below) for what's filterable; the backend
   * validates every clause against the same registry. Omitted/empty =
   * unfiltered. */
  filters?: FilterClause[];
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

/** Mirrors IChatAgent.stream()'s shape in modules/agentic/contracts/chat_agent.py. */
export interface StreamedAnswer {
  /** Tool activity (live) interleaved with the final answer's text (chunked)
   * -- see AskStreamEvent. Narrow on `.kind` to tell them apart. */
  events: AsyncIterable<AskStreamEvent>;
  /** Resolves once `events` has been fully consumed. */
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
  /** What Search can filter on -- field names, value types, operators, and
   * (for enumerable fields) legal values. The filter panel renders itself
   * from this rather than hardcoding which fields exist. */
  getSearchFilters(): Promise<FiltersResponse>;
  ask(question: string, opts: AskOptions): Promise<StreamedAnswer>;
  /** Resolves raw filesystem paths (a file/folder picker selection or a
   * drag-and-drop) to their indexed job_ids -- desktop-only, see ScopeItem. */
  resolveScope(paths: string[]): Promise<ScopeItem[]>;
  listChats(): Promise<ChatSummary[]>;
  getChatMessages(chatId: string): Promise<ChatMessage[]>;
  deleteChat(chatId: string): Promise<void>;
}
