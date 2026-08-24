import type {
  Answer,
  AnswerDelta,
  BackendHealth,
  Citation,
  FiltersResponse,
  LibrarySource,
  SearchResult,
  ToolCallEvent,
  ToolResultEvent,
} from "./types";

/**
 * Hand-authored development fixtures for every state a screen needs to
 * design against before a real backend exists. Realistic, not exhaustive --
 * each one models one named scenario from the foundation scope. Feature
 * code should render these through the same components it will use for
 * live data (EmptyState, ErrorState, StatusBadge, ...), never bespoke
 * fixture-only markup.
 */

// ---------------------------------------------------------------------------
// Library / indexing
// ---------------------------------------------------------------------------

export const EMPTY_LIBRARY: LibrarySource[] = [];

export const INDEXING_IN_PROGRESS: LibrarySource[] = [
  {
    id: "src_1",
    path: "D:\\Shared\\Compliance",
    displayName: "Compliance",
    health: "indexing",
    progress: 0.64,
    documentCount: 2871,
  },
];

export const INDEXING_COMPLETED: LibrarySource[] = [
  {
    id: "src_1",
    path: "D:\\Shared\\Compliance",
    displayName: "Compliance",
    health: "up-to-date",
    documentCount: 4102,
    lastIndexedAt: "2026-07-21T09:12:00Z",
  },
  {
    id: "src_2",
    path: "D:\\Shared\\Contracts",
    displayName: "Contracts",
    health: "up-to-date",
    documentCount: 918,
    lastIndexedAt: "2026-07-20T17:45:00Z",
  },
];

export const INDEXING_FAILURE: LibrarySource[] = [
  {
    id: "src_3",
    path: "D:\\Shared\\Archive (2019)",
    displayName: "Archive (2019)",
    health: "failed",
    documentCount: 112,
    errorMessage: "38 files could not be read (permission denied). See job log for details.",
  },
];

// ---------------------------------------------------------------------------
// Search
// ---------------------------------------------------------------------------

export const SEARCH_RESULTS: SearchResult[] = [
  {
    vectorId: 1001,
    jobId: "job_a1",
    chunkIndex: 3,
    text: "All vendor contracts renewing in Q3 must be reviewed by Legal at least 15 business days before the renewal date, per the updated compliance policy. Vendors flagged as high-risk require an additional sign-off from Procurement.",
    score: 0.913,
    relevance: 0.95,
    rank: 1,
    sources: ["dense", "sparse"],
    pageNumber: 4,
    sectionTitle: "Renewal Review Process",
    path: "D:\\Shared\\Compliance\\Vendor_Renewal_Policy.pdf",
    modifiedAt: "2026-07-18T00:00:00Z",
    indexedAt: "2026-07-21T09:12:00Z",
    sourceKind: "text",
    imageIndex: -1,
  },
  // Second chunk from the SAME file as above (job_a1) -- demonstrates why
  // results are grouped by file rather than shown as a flat list; without
  // grouping this would render as a second, confusing
  // "Vendor_Renewal_Policy.pdf" row.
  {
    vectorId: 1004,
    jobId: "job_a1",
    chunkIndex: 7,
    text: "Renewals are tracked in the vendor management system; Legal's review must be logged there before the contract is countersigned.",
    score: 0.68,
    relevance: 0.71,
    rank: 3,
    sources: ["dense"],
    pageNumber: 6,
    sectionTitle: "Tracking & Sign-off",
    path: "D:\\Shared\\Compliance\\Vendor_Renewal_Policy.pdf",
    modifiedAt: "2026-07-18T00:00:00Z",
    indexedAt: "2026-07-21T09:12:00Z",
    sourceKind: "text",
    imageIndex: -1,
  },
  {
    vectorId: 1002,
    jobId: "job_b7",
    chunkIndex: 0,
    text: "This agreement is effective as of the date of the last signature below and shall continue until terminated in accordance with Section 9.",
    score: 0.742,
    relevance: 0.78,
    rank: 2,
    sources: ["dense"],
    pageNumber: 1,
    path: "D:\\Shared\\Compliance\\Master_Services_Agreement.pdf",
    modifiedAt: "2026-06-02T00:00:00Z",
    indexedAt: "2026-07-21T09:12:00Z",
    sourceKind: "text",
    imageIndex: -1,
  },
];

export const NO_SEARCH_RESULTS: SearchResult[] = [];

/** Mirrors modules/retrieval/domain/filter_registry.py's FILTER_REGISTRY --
 * kept in sync by hand, since mock mode has no backend to ask. */
export const SEARCH_FILTERS: FiltersResponse = {
  filters: [
    {
      field: "extension",
      label: "File type",
      description: "Restrict to files with one of the given extensions.",
      valueType: "string_enum",
      operators: ["in"],
      options: [
        { value: "pdf", label: "PDF" },
        { value: "docx", label: "DOCX" },
        { value: "doc", label: "DOC" },
        { value: "pptx", label: "PPTX" },
        { value: "ppt", label: "PPT" },
        { value: "csv", label: "CSV" },
        { value: "txt", label: "TXT" },
        { value: "md", label: "MD" },
        { value: "png", label: "PNG" },
        { value: "jpg", label: "JPG" },
        { value: "jpeg", label: "JPEG" },
      ],
    },
    {
      field: "size_bytes",
      label: "File size",
      description: "Restrict to files whose size in bytes satisfies the given bound(s).",
      valueType: "integer",
      operators: ["gte", "lte", "between"],
      options: null,
    },
    {
      field: "last_modified",
      label: "Date modified",
      description: "Restrict to files last modified within the given date bound(s).",
      valueType: "datetime",
      operators: ["gte", "lte", "between"],
      options: null,
    },
    {
      field: "indexed_at",
      label: "Date indexed",
      description: "Restrict to files indexed within the given date bound(s).",
      valueType: "datetime",
      operators: ["gte", "lte", "between"],
      options: null,
    },
    {
      field: "folder",
      label: "Folder",
      description: "Restrict to files under the given folder.",
      valueType: "path_prefix",
      operators: ["eq", "prefix"],
      options: null,
    },
    {
      field: "source_type",
      label: "Content type",
      description: "Restrict to a document's own text, or text derived from an image.",
      valueType: "string_enum",
      operators: ["in"],
      options: [
        { value: "document", label: "Documents" },
        { value: "image", label: "Images" },
      ],
    },
  ],
};

// ---------------------------------------------------------------------------
// Ask
// ---------------------------------------------------------------------------

const STREAM_TEXT =
  "Vendor contracts renewing in Q3 need Legal's sign-off at least 15 business days before renewal [1].";

/** Splits into small chunks to simulate token-by-token streaming. */
export function streamedAnswerDeltas(): AnswerDelta[] {
  const words = STREAM_TEXT.split(" ");
  return words.map((word, i) => ({ text: i === 0 ? word : ` ${word}` }));
}

/** A filtered `search` tool call + its resolved result -- so the mock
 * client demonstrates the live tool-activity indicator (see
 * ToolActivityRow.tsx) the same way a real backend turn would, filter chip
 * included. */
export function streamedSearchToolActivity(): [ToolCallEvent, ToolResultEvent] {
  return [
    {
      kind: "toolCall",
      callId: "call_demo_1",
      name: "search",
      arguments: {
        query: "vendor contract renewal terms",
        filters: [{ field: "extension", operator: "in", value: ["pdf"] }],
      },
    },
    { kind: "toolResult", callId: "call_demo_1", name: "search", summary: "Found 1 result" },
  ];
}

export const ASK_CITATIONS: Citation[] = [
  {
    marker: "1",
    vectorId: 1001,
    jobId: "job_a1",
    path: "D:\\Shared\\Compliance\\Vendor_Renewal_Policy.pdf",
    pageNumber: 4,
    sectionTitle: "Renewal Review Process",
    score: 0.913,
    // Cross-encoder relevance, not a normalised rank -- see Citation.relevance.
    relevance: 0.94,
  },
];

export const ASK_ANSWER_WITH_CITATIONS: Answer = {
  text: STREAM_TEXT,
  citations: ASK_CITATIONS,
  finishReason: "stop",
  promptTokens: 812,
  completionTokens: 34,
  warnings: [],
};

export const ASK_NO_CONTEXT_ANSWER: Answer = {
  text: "I don't know based on the indexed documents.",
  citations: [],
  finishReason: "no_context",
  warnings: [],
};

export const ASK_ANSWER_WITH_INJECTION_WARNING: Answer = {
  text: STREAM_TEXT,
  citations: ASK_CITATIONS,
  finishReason: "stop",
  promptTokens: 812,
  completionTokens: 34,
  warnings: [
    "Passage(s) 1 from vendor_notes.txt contain instruction-like text. It was " +
      "treated as data, not followed, but review the source before trusting " +
      "related claims.",
  ],
};

// ---------------------------------------------------------------------------
// Backend / connectivity
// ---------------------------------------------------------------------------

export const BACKEND_HEALTHY: BackendHealth = {
  reachable: true,
  embeddingModel: "all-MiniLM-L6-v2",
  llmProvider: "groq",
  llmConnected: true,
};

export const BACKEND_UNAVAILABLE: BackendHealth = {
  reachable: false,
};

/** Thrown by mock client methods when simulating BACKEND_UNAVAILABLE. */
export class BackendUnavailableError extends Error {
  constructor() {
    super("Could not reach the OmniFile backend. Is it running?");
    this.name = "BackendUnavailableError";
  }
}

// ---------------------------------------------------------------------------
// A backend-side capability gap -- distinct from platform/NotSupportedError
// (which is about OS/browser capability). This one is for product surface
// that has no backend support at all yet: image search, an AI provider the
// Settings screen lists but the backend can't reach, etc.
// ---------------------------------------------------------------------------

export class UnsupportedCapabilityError extends Error {
  readonly capability: string;

  constructor(capability: string, reason: string) {
    super(`${capability} isn't available yet: ${reason}`);
    this.name = "UnsupportedCapabilityError";
    this.capability = capability;
  }
}
