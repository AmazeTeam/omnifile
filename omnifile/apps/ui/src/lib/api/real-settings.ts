/**
 * apps/api/routes/settings.py's real surface. Scope matches the backend
 * exactly: GenerationConfig fields + RetrievalConfig.default_top_k -- the
 * only values that are cheap to change live (no embedding-model reload).
 * Embedding model itself is deliberately not exposed here; changing it
 * invalidates every existing vector, an operational decision, not a
 * settings toggle.
 */
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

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
  const response = await fetch(new URL("/settings", API_BASE_URL));
  return asJson<Settings>(response);
}

/** Rebuilds the running AnswerService in place -- takes effect on the very
 * next Ask call, no restart. See routes/settings.py's _rebuild_answer_service. */
export async function updateSettings(update: SettingsUpdate): Promise<Settings> {
  const response = await fetch(new URL("/settings", API_BASE_URL), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(update),
  });
  return asJson<Settings>(response);
}

export async function testConnection(): Promise<TestConnectionResult> {
  const response = await fetch(new URL("/settings/test-connection", API_BASE_URL), {
    method: "POST",
  });
  return asJson<TestConnectionResult>(response);
}
