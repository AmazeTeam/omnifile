import { getApiBaseUrl } from "./backend-mode";
import type { BackendHealth } from "./types";

/**
 * Real GET /health -- both apps/api and apps/api_cloud expose it identically;
 * getApiBaseUrl() (backend-mode.ts) decides which one this checks. Only
 * `reachable` is real today; embeddingModel/llmProvider/llmConnected stay
 * undefined (optional in BackendHealth) until /health itself reports them.
 */
export async function realGetBackendHealth(): Promise<BackendHealth> {
  try {
    const response = await fetch(new URL("/health", getApiBaseUrl()));
    if (!response.ok) return { reachable: false };
    const body = (await response.json()) as { reachable?: boolean };
    return { reachable: body.reachable ?? true };
  } catch {
    return { reachable: false };
  }
}
