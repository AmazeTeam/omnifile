/**
 * Local (sentence-transformers/HuggingFace) embedding model management: list
 * what's cached, and pull a missing one with progress. Desktop-only, same
 * getApiBaseUrl()/getFetchCredentials plumbing as real-ollama.ts -- mirrors
 * that file's shape exactly, just against apps/api/routes/local_models.py
 * instead of routes/ollama.py.
 */
import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";

export interface LocalModel {
  name: string;
  sizeBytes: number;
  modifiedAt: string | null;
}

export interface LocalModelsResult {
  models: LocalModel[];
}

export interface LocalModelPullStatus {
  model: string;
  status: string;
  completedBytes: number;
  totalBytes: number;
  fraction: number;
  done: boolean;
  error: string | null;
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

export async function listLocalModels(): Promise<LocalModelsResult> {
  const response = await fetch(new URL("/local-models/models", getApiBaseUrl()), {
    credentials: getFetchCredentials(),
  });
  return asJson<LocalModelsResult>(response);
}

export async function pullLocalModel(model: string): Promise<LocalModelPullStatus> {
  const response = await fetch(new URL("/local-models/models/pull", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: getFetchCredentials(),
    body: JSON.stringify({ model }),
  });
  return asJson<LocalModelPullStatus>(response);
}

export async function getLocalModelPullStatus(model: string): Promise<LocalModelPullStatus> {
  const url = new URL("/local-models/models/pull/status", getApiBaseUrl());
  url.searchParams.set("model", model);
  const response = await fetch(url, { credentials: getFetchCredentials() });
  return asJson<LocalModelPullStatus>(response);
}
