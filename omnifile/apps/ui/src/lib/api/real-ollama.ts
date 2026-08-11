/**
 * Ollama model management: list installed models, pull a missing one with
 * progress, and machine-based recommendations. Desktop-only (cloud has no
 * local machine to run Ollama on) -- same getApiBaseUrl()/getFetchCredentials
 * plumbing as real-settings.ts anyway, so this stays consistent even though
 * cloud mode never calls it.
 */
import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";

export interface OllamaModel {
  name: string;
  sizeBytes: number;
  digest: string;
  modifiedAt: string | null;
}

export interface OllamaModelsResult {
  reachable: boolean;
  models: OllamaModel[];
  error: string | null;
}

export interface OllamaPullStatus {
  model: string;
  status: string;
  completedBytes: number;
  totalBytes: number;
  fraction: number;
  done: boolean;
  error: string | null;
}

export type ModelRole = "llm" | "vlm" | "embedding";

export interface MachineSpec {
  totalRamGb: number;
  cpuArch: string;
  osName: string;
  cpuCores: number;
}

export interface ModelRecommendation {
  role: ModelRole;
  model: string;
  minRamGb: number;
  approxSizeGb: number;
  notes: string;
  installed: boolean;
}

export interface Recommendations {
  machine: MachineSpec;
  recommendations: ModelRecommendation[];
  reachable: boolean;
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

export async function listOllamaModels(): Promise<OllamaModelsResult> {
  const response = await fetch(new URL("/ollama/models", getApiBaseUrl()), {
    credentials: getFetchCredentials(),
  });
  return asJson<OllamaModelsResult>(response);
}

export async function pullOllamaModel(model: string): Promise<OllamaPullStatus> {
  const response = await fetch(new URL("/ollama/models/pull", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    credentials: getFetchCredentials(),
    body: JSON.stringify({ model }),
  });
  return asJson<OllamaPullStatus>(response);
}

export async function getPullStatus(model: string): Promise<OllamaPullStatus> {
  const url = new URL("/ollama/models/pull/status", getApiBaseUrl());
  url.searchParams.set("model", model);
  const response = await fetch(url, { credentials: getFetchCredentials() });
  return asJson<OllamaPullStatus>(response);
}

export async function getRecommendations(role?: ModelRole): Promise<Recommendations> {
  const url = new URL("/ollama/recommendations", getApiBaseUrl());
  if (role) url.searchParams.set("role", role);
  const response = await fetch(url, { credentials: getFetchCredentials() });
  return asJson<Recommendations>(response);
}
