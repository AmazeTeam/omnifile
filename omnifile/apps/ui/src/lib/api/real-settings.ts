/**
 * Settings' AI section -- same shape and same relative routes on both
 * backends (apps/api/routes/settings.py desktop-side, apps/api_cloud/routes/
 * settings.py cloud-side, sharing their wire types via api_shared/wire.py),
 * so this one client works unmodified in either mode via getApiBaseUrl()/
 * getFetchCredentials(). Cloud's version of "current config" is scoped to
 * the signed-in tenant; desktop's is one process-wide config -- that
 * distinction lives entirely in which backend answers the request, not here.
 * Scope matches the backend exactly: GenerationConfig fields +
 * RetrievalConfig.default_top_k -- the only values that are cheap to change
 * live (no embedding-model reload). Embedding model itself is deliberately
 * not exposed here; changing it invalidates every existing vector, an
 * operational decision, not a settings toggle.
 */
import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";

export type Provider = "groq" | "ollama";

export interface Settings {
  provider: Provider;
  model: string;
  baseUrl: string;
  temperature: number;
  maxTokens: number;
  contextTokens: number;
  defaultTopK: number;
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
}

export type SettingsUpdate = Partial<Settings>;

export interface TestConnectionResult {
  success: boolean;
  latencyMs: number | null;
  message: string;
}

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

export async function testConnection(): Promise<TestConnectionResult> {
  const response = await fetch(new URL("/settings/test-connection", getApiBaseUrl()), {
    method: "POST",
    credentials: getFetchCredentials(),
  });
  return asJson<TestConnectionResult>(response);
}
