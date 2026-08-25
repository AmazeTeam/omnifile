/**
 * PROVISIONAL for every route except /search. Most shapes in this file are
 * still a best-effort guess at what `apps/api` will eventually return --
 * every route but GET /search is still a one-line stub. SearchResult below
 * is now a REAL SHAPE end to end: apps/api/routes/search.py returns exactly
 * this. Once more routes are real, generate a client from apps/api's OpenAPI
 * schema (`openapi-typescript` or `orval`) and delete this file's
 * hand-written types; do not hand-maintain both.
 *
 * Two different levels of confidence live here, marked per-type:
 *   REAL SHAPE   -- mirrors a dataclass that exists today in
 *                   omnifile/modules/shared/schemas.py. Field names are
 *                   camelCased for TS convention; confirm against the real
 *                   OpenAPI schema once it exists, since FastAPI's default
 *                   JSON casing may differ.
 *   INFERRED     -- no backend schema exists for this concept at all (e.g.
 *                   a persisted list of tracked folders). Shaped from the
 *                   product requirement, not from code. Expect this to
 *                   change more than the REAL SHAPE types once the API
 *                   layer is actually designed.
 */

// ---------------------------------------------------------------------------
// Search & retrieval -- REAL SHAPE (modules/shared/schemas.py: SearchResult)
// ---------------------------------------------------------------------------

export type SearchStrategy = "dense" | "sparse" | "hybrid";

export interface SearchResult {
  vectorId: number;
  jobId: string;
  chunkIndex: number;
  text: string;
  /** Raw ranking score -- an RRF value without a reranker, a cross-encoder
   * logit (-9..+9) with one. NOT a percentage and NOT displayable: dividing
   * logits by the set maximum is what produced "-309%" in Search. */
  score: number;
  /** Calibrated 0..1 relevance, or null when nothing measured it. The only
   * value that may be shown as a percentage. */
  relevance: number | null;
  rank: number;
  /** Which retriever(s) contributed this hit -- e.g. ["dense"], ["dense", "sparse"]. */
  sources: string[];
  pageNumber?: number;
  sectionTitle?: string;
  /**
   * RESOLVED (was INFERRED): the retrieval layer's own SearchResult
   * dataclass still has no path field, but apps/api/routes/search.py now
   * joins against MetadataDB server-side and returns it on every result --
   * the decision this comment used to flag (server join vs. frontend N+1)
   * was made in favor of the server join. A result with no resolvable
   * metadata record is dropped by the endpoint rather than sent with a
   * missing name.
   */
  path: string;
  /**
   * modifiedAt is real -- resolved from MetadataRecord.basic.last_modified
   * in the same server-side join as path. indexedAt is a reasonable proxy
   * (MetadataRecord.created_at, i.e. when the metadata row was written),
   * not a dedicated "indexed at" field -- none exists on the backend today.
   * Both stay optional/absent-safe since a record found with no timestamp
   * is possible.
   */
  modifiedAt?: string;
  indexedAt?: string;
  /** "text" (the document's own text) or "image" (VLM caption/OCR text from
   * an embedded image) -- imageIndex is -1 for "text", >= 0 for "image".
   * Powers the Search screen's All/Documents/Images filter. Not equivalent
   * to file-type.ts's extension-based icon inference: a PDF with embedded
   * images has image-derived chunks despite a .pdf extension. */
  sourceKind: "text" | "image";
  imageIndex: number;
}

// ---------------------------------------------------------------------------
// Search filters -- REAL SHAPE (modules/retrieval/domain/filter_registry.py,
// apps_shared/wire.py's FilterFieldOut/FiltersOut)
// ---------------------------------------------------------------------------

/** One criterion in a search request, e.g.
 * {field: "extension", operator: "in", value: ["pdf", "docx"]}. Mirrors
 * modules/shared/schemas.py's FilterClause -- the backend validates every
 * clause against FILTER_REGISTRY, so an unknown field/operator/value shape
 * is rejected with a 400, not a silent no-op. */
export interface FilterClause {
  field: string;
  operator: "in" | "eq" | "gte" | "lte" | "between" | "prefix";
  value: unknown;
}

export interface FilterOption {
  value: string;
  label: string;
}

/** One entry in GET /search/filters' response -- self-describing enough to
 * build a UI control (or, eventually, an LLM tool call) from this alone. */
export interface FilterField {
  field: string;
  label: string;
  description: string;
  valueType: "string_enum" | "integer" | "datetime" | "path_prefix";
  operators: FilterClause["operator"][];
  options: FilterOption[] | null;
}

export interface FiltersResponse {
  filters: FilterField[];
}

// ---------------------------------------------------------------------------
// Ask / generation -- REAL SHAPE (modules/shared/schemas.py: Answer, Citation)
// ---------------------------------------------------------------------------

export interface Citation {
  /** The [n] marker as it appears in the answer text. */
  marker: string;
  vectorId: number;
  jobId: string;
  path: string | null;
  pageNumber?: number;
  sectionTitle?: string;
  /** Raw ranking score of the underlying search result. NOT a relevance
   * measure: with hybrid search it is an RRF fusion score (~0.016 for the best
   * hit), which is only meaningful relative to the other hits in the same
   * result set. Do not display it. */
  score: number;
  /** Calibrated relevance in 0..1, or null when nothing measured it (no
   * reranker configured). Only this may be shown as a percentage -- deriving
   * one from `score` made the top hit read "100%" even when every passage was
   * irrelevant. */
  relevance: number | null;
}

/**
 * `no_context` -- retrieval found nothing, so no answer was attempted.
 * `ungrounded` -- an answer was generated but could not be tied to a retrieved
 * passage (it cited nothing, or cited a passage number that does not exist)
 * and did not survive its one repair attempt, so the backend refused it. Both
 * mean "the indexed documents did not answer this" and are presented alike.
 */
export type FinishReason = "stop" | "no_context" | "ungrounded" | "length" | "error";

/** The two reasons the backend declined to answer rather than answering. */
export function isRefusal(reason: FinishReason | undefined): boolean {
  return reason === "no_context" || reason === "ungrounded";
}

export interface Answer {
  text: string;
  citations: Citation[];
  finishReason: FinishReason;
  promptTokens?: number;
  completionTokens?: number;
  /**
   * Advisory only -- omnifile/modules/generation/domain/injection.py flagged
   * a retrieved source document as containing instruction-like text. The text
   * was still sent to the model as data, never followed as a command; this is
   * the user-facing signal that a document tried, so they can judge whether it
   * succeeded. Empty array (not absent) when nothing was flagged.
   */
  warnings: string[];
}

/** One streamed token/text fragment, before the final Answer is assembled. */
export interface AnswerDelta {
  text: string;
}

// ---------------------------------------------------------------------------
// Ask tool activity -- REAL SHAPE (modules/agentic/contracts/chat_agent.py:
// ChatStreamEvent). The chat agent decides per-question whether answering
// needs a tool (search, propose_organization) at all -- these are the live
// "the model is using a tool right now" events that decision produces,
// emitted from apps/api's /ask SSE stream as `tool_call`/`tool_result`
// frames genuinely as the agent<->tools loop runs (not synthesized after the
// fact -- see that route's own docstring).
// ---------------------------------------------------------------------------

/** The model just asked to call a tool -- nothing has run yet. `arguments`'
 * shape depends on `name` (e.g. "search" -> {query, filters?}); components
 * narrow it themselves, see format-tool-activity.ts. */
export interface ToolCallEvent {
  kind: "toolCall";
  callId: string;
  name: string;
  arguments: Record<string, unknown>;
}

/** That tool call finished. `summary` is short and human-readable (e.g.
 * "Found 3 results") -- never the raw passage/plan text, which can be
 * arbitrarily long. */
export interface ToolResultEvent {
  kind: "toolResult";
  callId: string;
  name: string;
  summary: string;
}

export interface TextDeltaEvent {
  kind: "delta";
  text: string;
}

/** What StreamedAnswer.events yields, in order: zero or more tool_call/
 * tool_result pairs (live, while the turn is still running), then the
 * final answer's text as delta events. */
export type AskStreamEvent = TextDeltaEvent | ToolCallEvent | ToolResultEvent;

// ---------------------------------------------------------------------------
// Ask scope -- REAL SHAPE (apps/api/routes/ask.py: ScopeItemOut, ScopeResolveResponse)
// Desktop-only: resolving a raw filesystem path to job_ids needs a local
// filesystem, which a cloud/Drive deployment doesn't have.
// ---------------------------------------------------------------------------

/** One raw path (file or folder) resolved to the indexed documents under it. */
export interface ScopeItem {
  path: string;
  name: string;
  isFolder: boolean;
  jobIds: string[];
  docCount: number;
}

// ---------------------------------------------------------------------------
// Chats -- REAL SHAPE (apps/api_shared/wire.py: ChatSummaryOut, ChatMessageOut;
// apps/api/routes/chats.py, apps/api_cloud/routes/chats.py)
// ---------------------------------------------------------------------------

/** One row in the chat tray -- GET /chats. */
export interface ChatSummary {
  id: string;
  title: string;
  createdAt: string;
  updatedAt: string;
}

/** One persisted turn -- GET /chats/{id}/messages. */
export interface ChatMessage {
  role: "user" | "assistant";
  text: string;
  citations: Citation[];
  createdAt: string;
}

// ---------------------------------------------------------------------------
// Indexing job status -- REAL SHAPE (the JobStatus enum + engine.status()'s
// {counts, enqueued, discovery_done, active} dict, both as implemented today
// in modules/text_indexing/application/engine.py).
// ---------------------------------------------------------------------------

export type JobStatus =
  | "queued_extract"
  | "extracting"
  | "queued_embed"
  | "embedding"
  | "queued_store"
  | "storing"
  | "done"
  | "failed";

export interface IndexRunStatus {
  counts: Partial<Record<JobStatus, number>>;
  enqueued: number;
  discoveryDone: boolean;
  active: boolean;
}

// ---------------------------------------------------------------------------
// Library sources -- INFERRED. No backend concept of a persisted, named,
// re-indexable "source" exists yet; indexing today is a one-shot CLI/engine
// run over a folder path. This shape exists so the Library screen has
// something to design against -- treat it as the least stable part of this
// file.
// ---------------------------------------------------------------------------

// "pending": picked via the folder dialog but not yet started -- deliberately
// not auto-started so the user has a chance to change Settings (LLM/VLM/
// embedding provider) or IndexingControlPanel's worker/batch config first.
// Distinct from "queued": queued means the engine is busy right now and this
// run will start itself the moment it frees up; pending never starts on its
// own, only on an explicit "Start indexing" click (see useLibrary.addFolder).
export type SourceHealth = "up-to-date" | "indexing" | "failed" | "queued" | "pending";

export interface LibraryFailedFile {
  path: string;
  reason: string;
}

/** A document that finished indexing but lost some of its images to a failed
 * vision-model call. Its text is searchable; those images' content is not --
 * which is otherwise indistinguishable from a fully-indexed document. */
export interface LibraryPartialFile {
  path: string;
  totalImages: number;
  failedImages: number;
  reason?: string;
}

/** Live detail for an in-flight run, so progress can name what it is doing
 * rather than only moving a bar. */
export interface LibraryProgressDetail {
  /** File currently in the pipeline. */
  currentFile?: string;
  /** Human-readable stage, e.g. "Extracting text". */
  currentStage?: string;
  /** Files finished so far in this run. */
  completed: number;
  /** Files discovered so far. Grows while discovery is still walking. */
  total: number;
  /** Seconds remaining, estimated from observed throughput. Absent until
   * enough files have completed for the estimate to mean anything. */
  etaSeconds?: number;
}

export interface LibrarySource {
  id: string;
  path: string;
  displayName: string;
  /** True for a folder, false for a single file -- undefined on any source
   * added before this field existed, treated as a folder (the only kind
   * Library's own "Add Folder" flow ever created). A single-file source
   * exists because Ask's "Index this file" action can attach and index one
   * specific file without its containing folder being tracked at all. */
  isFolder?: boolean;
  health: SourceHealth;
  /** 0-1, only meaningful while health === "indexing". */
  progress?: number;
  documentCount?: number;
  lastIndexedAt?: string;
  /** Present only when health === "failed" -- a total/connection-level
   * failure (couldn't start, lost connection), not a per-file one. */
  errorMessage?: string;
  /** Real per-file failures within an otherwise-successful run (health
   * stays "up-to-date" -- a source with some failed files is still usable
   * for the rest). Backed by apps/api's real per-job error tracking. */
  failedCount?: number;
  failedFiles?: LibraryFailedFile[];
  /** Documents that completed with one or more images unanalysed. */
  partialFiles?: LibraryPartialFile[];
  /** Live stage/file/ETA detail, present only while health === "indexing". */
  progressDetail?: LibraryProgressDetail;
}

// ---------------------------------------------------------------------------
// Backend/LLM connectivity -- INFERRED (the Streamlit tool's status strip
// composes this from several factory calls; no single endpoint returns it).
// ---------------------------------------------------------------------------

export interface BackendHealth {
  reachable: boolean;
  embeddingModel?: string;
  llmProvider?: "groq" | "ollama";
  llmConnected?: boolean;
}
