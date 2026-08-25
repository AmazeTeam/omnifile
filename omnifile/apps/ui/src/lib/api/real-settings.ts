/**
 * Settings' AI section -- same shape and same relative routes on both
 * backends (apps/api/routes/settings.py desktop-side, apps/api_cloud/routes/
 * settings.py cloud-side, sharing their wire types via api_shared/wire.py),
 * so this one client works unmodified in either mode via getApiBaseUrl()/
 * getFetchCredentials(). Cloud's version of "current config" is scoped to
 * the signed-in tenant; desktop's is one process-wide config -- that
 * distinction lives entirely in which backend answers the request, not here.
 * Scope matches the backend exactly: GenerationConfig + ImageAnalysisConfig
 * fields + RetrievalConfig.default_top_k. Embedding settings are a separate
 * contract (EmbeddingSettings/getEmbeddingSettings/updateEmbeddingSettings
 * below) since a live change there is refused unless the index is empty --
 * it invalidates every existing vector, an operational decision the backend
 * enforces, not something this client can just fire-and-forget like the rest.
 */
import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";

export type Provider = "groq" | "ollama";

/** Which retriever(s) a query uses when nothing else says otherwise -- see
 * modules/shared/schemas.py's SearchStrategy. Applies to both Search (GET
 * /search's own `strategy` param, when the caller doesn't set one -- the
 * Search UI never does) and Ask (RagAnswerer reads the same RetrievalConfig
 * instance). */
export type SearchMode = "dense" | "sparse" | "hybrid";

export interface Settings {
  provider: Provider;
  model: string;
  baseUrl: string;
  temperature: number;
  maxTokens: number;
  contextTokens: number;
  defaultTopK: number;
  /** Retrieval strategy default, and whether the cross-encoder reranker
   * runs afterward -- both apply to Search and Ask alike. Changing
   * searchMode takes effect on the very next query; rerankingEnabled
   * rebuilds the running search service (reloads the BM25 index, and the
   * reranker model if turning it on), so it's a little slower to save. */
  searchMode: SearchMode;
  rerankingEnabled: boolean;
  apiKeyPresent: boolean;
  /** Whether prompt-injection defences are active. Always true in a normal build. */
  promptHardening: boolean;
  /**
   * Whether this backend will honour a promptHardening change at all -- true
   * only when started with OMNIFILE_ENABLE_INJECTION_DEMO=1. The server is the
   * authority here; the UI's own build-time flag decides whether the control is
   * compiled in, this decides whether flipping it would do anything.
   */
  injectionDemoAvailable: boolean;

  /** VLM (image analysis). A change here rebuilds nothing live -- it takes
   * effect on the backend's NEXT start (see routes/settings.py's module
   * docstring for why); the Settings UI must say so, not imply it's instant
   * the way the LLM fields above are. */
  vlmProvider: Provider;
  vlmModel: string;
  vlmBaseUrl: string;
  vlmApiKeyPresent: boolean;
}

export type SettingsUpdate = Partial<Settings>;

export interface TestConnectionResult {
  success: boolean;
  latencyMs: number | null;
  message: string;
}

/** Embedding provider -- "local" (sentence-transformers, in-process) or
 * "ollama". Deliberately a separate type/contract from Settings above: a
 * live change here is refused (409) unless the index is empty, since it
 * invalidates every existing vector -- see EmbeddingSettings below. */
export type EmbeddingProvider = "local" | "ollama";

export interface EmbeddingSettings {
  provider: EmbeddingProvider;
  model: string;
  ollamaBaseUrl: string;
  /** How many files are currently indexed -- 0 is the only state a change
   * here is allowed in. Drives the UI's disabled-Save warning banner. */
  indexedFileCount: number;
}

export type EmbeddingSettingsUpdate = Partial<
  Pick<EmbeddingSettings, "provider" | "model" | "ollamaBaseUrl">
>;

async function asJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = body?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `${response.status} ${response.statusText}`
    );
  }
  return (await response.json()) as T;
}

export async function getSettings(): Promise<Settings> {
  const response = await fetch(new URL("/settings", getApiBaseUrl()), {
    credentials: getFetchCredentials(),
  });
  return asJson<Settings>(response);
}

/** Rebuilds the running AnswerService in place -- takes effect on the very
 * next Ask call, no restart. See routes/settings.py's _rebuild_answer_service
 * (desktop) / apps/api_cloud's own copy (cloud, tenant-scoped). */
export async function updateSettings(update: SettingsUpdate): Promise<Settings> {
  const response = await fetch(new URL("/settings", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: getFetchCredentials(),
    body: JSON.stringify(update),
  });
  return asJson<Settings>(response);
}

export async function testConnection(
  target: "llm" | "vlm" = "llm"
): Promise<TestConnectionResult> {
  const url = new URL("/settings/test-connection", getApiBaseUrl());
  url.searchParams.set("target", target);
  const response = await fetch(url, {
    method: "POST",
    credentials: getFetchCredentials(),
  });
  return asJson<TestConnectionResult>(response);
}

export async function getEmbeddingSettings(): Promise<EmbeddingSettings> {
  const response = await fetch(new URL("/settings/embedding", getApiBaseUrl()), {
    credentials: getFetchCredentials(),
  });
  return asJson<EmbeddingSettings>(response);
}

/** Throws (with the server's 409 message) if the index isn't empty -- the
 * caller should show that message rather than retry. */
export async function updateEmbeddingSettings(
  update: EmbeddingSettingsUpdate
): Promise<EmbeddingSettings> {
  const response = await fetch(new URL("/settings/embedding", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: getFetchCredentials(),
    body: JSON.stringify(update),
  });
  return asJson<EmbeddingSettings>(response);
}
