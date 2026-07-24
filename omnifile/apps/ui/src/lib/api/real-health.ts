import type { BackendHealth } from "./types";

/**
 * Real GET /health -- the endpoint has existed since main.py's first
 * version, but nothing called it: getBackendHealth stayed mock-backed even
 * after search/ask/indexing went real, so stopping the actual backend had
 * no visible effect anywhere in the app. Only `reachable` is real today;
 * embeddingModel/llmProvider/llmConnected stay undefined (optional in
 * BackendHealth) until /health itself reports them.
 */
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://127.0.0.1:8000";

export async function realGetBackendHealth(): Promise<BackendHealth> {
  try {
    const response = await fetch(new URL("/health", API_BASE_URL));
    if (!response.ok) return { reachable: false };
    const body = (await response.json()) as { reachable?: boolean };
    return { reachable: body.reachable ?? true };
  } catch {
    return { reachable: false };
  }
}
