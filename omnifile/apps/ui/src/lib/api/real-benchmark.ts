import { getApiBaseUrl } from "./backend-mode";

/**
 * apps/api/routes/benchmark.py's surface (TEST MODE ONLY -- registered on the
 * backend only when OMNIFILE_ENABLE_BENCHMARK=1). Wraps the BEIR benchmark
 * service: index / score / batch run on a background job, polled via status.
 *
 * Desktop-only: always talks to the local desktop backend (getApiBaseUrl
 * resolves there in Desktop mode). The benchmark UI is never shown in Cloud
 * mode, so no credentials handling is needed here.
 */

/**
 * Every operation the shared job runner can execute. The first three are BEIR
 * (POST /benchmark/run); the rest are corpus-evaluation steps started by their
 * own endpoints but polled through the same status contract.
 */
export type BenchmarkOperation =
  | "index"
  | "score"
  | "batch"
  | "build"
  | "generate"
  | "retrieve"
  | "auto-judge";

/** Only these three are valid for POST /benchmark/run. */
export type BeirOperation = Extract<BenchmarkOperation, "index" | "score" | "batch">;

export interface BenchmarkDataset {
  name: string;
  docs: number;
  note: string;
  indexed: boolean;
  indexed_at: string | null;
  n_docs: number | null;
  embedding_model: string | null;
  /** Isolated per-dataset database (omnifile_beir_<name>). */
  dbName: string;
  dataDir: string;
}

export interface DatasetsResponse {
  datasets: BenchmarkDataset[];
  /** The product database benchmarking is isolated FROM. */
  productDatabase: string;
  known: string[];
}

export interface RunRequest {
  operation: BeirOperation;
  dataset?: string;
  datasets?: string[];
  docs?: number;
  queries?: number;
  topK?: number;
  force?: boolean;
  useReranker?: boolean;
  rerankerModel?: string;
  extractWorkers?: number;
  embedWorkers?: number;
  storeWorkers?: number;
}

export interface RunResponse {
  jobId: string;
  status: string;
  operation: BenchmarkOperation;
}

export interface BenchmarkStatus {
  jobId: string;
  operation: BenchmarkOperation;
  status: "running" | "done" | "error";
  phase: string;
  current: number;
  total: number;
  /** True while the current phase has no countable units (download, BM25
   * build) -- render an indeterminate bar instead of a stuck 0%. */
  indeterminate: boolean;
  docsPerSec: number;
  elapsedSeconds: number;
  phaseElapsedSeconds: number;
  etaSeconds: number | null;
  /** True once cancellation was requested for this job. */
  cancelled: boolean;
  datasetsTotal: number;
  datasetsDone: number;
  currentDataset: string | null;
  error: string | null;
  log: string[];
}

export interface StrategyReport {
  ndcg: number;
  recall: number;
  precision: number;
  hit_rate: number;
  mrr: number;
  p50: number;
  p95: number;
  n: number;
}

export interface ScoreResult {
  dataset: string;
  reports: Record<string, StrategyReport>;
  queries: number;
  docs: number;
  top_k: number;
  embedding_model: string;
  dimension: number | null;
  indexed_at: string | null;
  use_reranker: boolean;
  reranker_model: string | null;
}

export interface BenchmarkResult {
  jobId: string;
  operation: BenchmarkOperation;
  provenance: {
    embeddingModel: string;
    topK: number;
    useReranker: boolean;
    rerankerModel: string | null;
    chunkConfig: { chunkSize: number; chunkOverlap: number };
    retrievalConfig: {
      denseWeight: number;
      sparseWeight: number;
      rrfK: number;
      candidateMultiplier: number;
    };
    gitCommit: string | null;
    timestamp: string;
  };
  result: {
    manifest?: Record<string, unknown>;
    results?: Record<string, ScoreResult>;
  };
}

async function asJson<T>(response: Response): Promise<T> {
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = (body as { detail?: unknown } | null)?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `${response.status} ${response.statusText}`
    );
  }
  return (await response.json()) as T;
}

export async function getBenchmarkDatasets(): Promise<DatasetsResponse> {
  return asJson<DatasetsResponse>(await fetch(new URL("/benchmark/datasets", getApiBaseUrl())));
}

export async function runBenchmark(request: RunRequest): Promise<RunResponse> {
  const response = await fetch(new URL("/benchmark/run", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(request),
  });
  return asJson<RunResponse>(response);
}

/** Ask a running job to stop. Work already committed is kept. */
export async function cancelBenchmarkJob(jobId: string): Promise<void> {
  await fetch(new URL(`/benchmark/cancel/${jobId}`, getApiBaseUrl()), { method: "POST" });
}

export async function getBenchmarkStatus(jobId: string): Promise<BenchmarkStatus> {
  return asJson<BenchmarkStatus>(
    await fetch(new URL(`/benchmark/status/${jobId}`, getApiBaseUrl()))
  );
}

export async function getBenchmarkResult(jobId: string): Promise<BenchmarkResult> {
  return asJson<BenchmarkResult>(
    await fetch(new URL(`/benchmark/result/${jobId}`, getApiBaseUrl()))
  );
}

/**
 * Fetch an export as text, for saving through the platform adapter.
 *
 * Deliberately NOT exposed as a URL for an `<a download>`: that attribute is
 * ignored cross-origin, and the Tauri webview has no download handler, so such
 * a link silently did nothing on desktop. Fetching over the same channel every
 * other API call uses (allowed by the webview's connect-src) works in both
 * environments.
 */
export async function fetchBenchmarkExport(
  jobId: string,
  format: "json" | "csv"
): Promise<string> {
  const url = new URL("/benchmark/export", getApiBaseUrl());
  url.searchParams.set("jobId", jobId);
  url.searchParams.set("format", format);

  const response = await fetch(url);
  if (!response.ok) {
    const body = await response.json().catch(() => null);
    const detail = (body as { detail?: unknown } | null)?.detail;
    throw new Error(
      typeof detail === "string" ? detail : `Export failed: ${response.status}`
    );
  }
  return response.text();
}
