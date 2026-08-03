import { getApiBaseUrl } from "./backend-mode";

/**
 * apps/api/routes/corpus_eval.py -- evaluating retrieval on the USER's own
 * documents (test mode only, desktop only). The three long steps (build,
 * generate, run) return a jobId polled through the shared /benchmark/status
 * endpoint, so this reuses the benchmark page's existing progress contract.
 */

export interface EvalProject {
  id: string;
  name: string;
  paths: string[];
  dbName: string;
  status: "created" | "indexed" | "ready" | "retrieved";
  createdAt: string;
  indexedAt?: string;
  lastRunAt?: string;
  documentCount?: number;
  numQueries: number;
  numJudgments: number;
  numHumanJudgments: number;
  strategiesRun: string[];
}

export interface EvalQuery {
  id: string;
  query: string;
  category: string;
  tags: string[];
  source_vector_id: number | null;
  source_path: string | null;
  source_excerpt: string | null;
}

export interface JudgingResult {
  /** String, not number: chunk ids exceed JS's 2^53 safe-integer range, so a
   * numeric id is silently rounded and no longer identifies the chunk. */
  vector_id: string;
  job_id: string;
  rank: number;
  best_rank: number;
  score: number;
  text: string;
  source_kind: string;
  image_index: number;
  page_number: number | null;
  section_title: string | null;
  path: string | null;
  /** Viewable file for an image result (null for text results). */
  image_path: string | null;
  strategies: string[];
  label: "relevant" | "not_relevant" | "highly_relevant" | null;
  /** Who produced the label. Only "human" is authoritative; "generated"
   * (pre-seeded from query generation) and "auto" (Auto Judge) are
   * suggestions the user can overwrite. */
  labelSource: "human" | "generated" | "auto" | null;
}

export interface JudgingQuery {
  query: EvalQuery;
  results: JudgingResult[];
  judged: number;
  total: number;
}

export interface MetricBlock {
  num_queries: number;
  ndcg_at_k: Record<string, number>;
  precision_at_k: Record<string, number>;
  hit_rate_at_k: Record<string, number>;
  mrr: number;
  score?: number;
}

export interface Coverage {
  total_queries: number;
  judged_queries: number;
  unjudged_queries: number;
  queries_without_relevant: number;
  retrieved_results: number;
  judged_results: number;
  human_judged_results: number;
  auto_judged_results: number;
  judged_fraction: number;
}

export interface EvalMetrics {
  k_values: number[];
  overall: MetricBlock;
  coverage: Coverage;
  primary_strategy: string | null;
  strategies: Record<string, { overall: MetricBlock; coverage: Coverage }>;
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

function url(path: string): URL {
  return new URL(path, getApiBaseUrl());
}

async function post<T>(path: string, body?: unknown): Promise<T> {
  return asJson<T>(
    await fetch(url(path), {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  );
}

export async function listEvalProjects(): Promise<EvalProject[]> {
  const data = await asJson<{ projects: EvalProject[] }>(await fetch(url("/eval/projects")));
  return data.projects;
}

export async function createEvalProject(name: string, paths: string[]): Promise<EvalProject> {
  return post<EvalProject>("/eval/projects", { name, paths });
}

export async function getEvalProject(id: string): Promise<EvalProject> {
  return asJson<EvalProject>(await fetch(url(`/eval/projects/${id}`)));
}

export async function deleteEvalProject(id: string): Promise<void> {
  await fetch(url(`/eval/projects/${id}`), { method: "DELETE" });
}

/** All three return a jobId polled via getBenchmarkStatus(). */
export async function buildEvalCorpus(id: string): Promise<{ jobId: string }> {
  return post<{ jobId: string }>(`/eval/projects/${id}/build`);
}

export async function generateEvalQueries(id: string, count: number): Promise<{ jobId: string }> {
  return post<{ jobId: string }>(`/eval/projects/${id}/generate`, { count });
}

export async function runEvalRetrieval(id: string, topK: number): Promise<{ jobId: string }> {
  return post<{ jobId: string }>(`/eval/projects/${id}/run`, { topK });
}

export async function listEvalQueries(id: string): Promise<EvalQuery[]> {
  const data = await asJson<{ queries: EvalQuery[] }>(
    await fetch(url(`/eval/projects/${id}/queries`))
  );
  return data.queries;
}

export async function addEvalQuery(id: string, text: string): Promise<EvalQuery> {
  return post<EvalQuery>(`/eval/projects/${id}/queries`, { text });
}

export async function updateEvalQuery(
  id: string,
  queryId: string,
  text: string
): Promise<EvalQuery> {
  return asJson<EvalQuery>(
    await fetch(url(`/eval/projects/${id}/queries/${queryId}`), {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ text }),
    })
  );
}

export async function deleteEvalQuery(id: string, queryId: string): Promise<void> {
  await fetch(url(`/eval/projects/${id}/queries/${queryId}`), { method: "DELETE" });
}

export async function getJudgingQueue(id: string): Promise<JudgingQuery[]> {
  const data = await asJson<{ queries: JudgingQuery[] }>(
    await fetch(url(`/eval/projects/${id}/judging`))
  );
  return data.queries;
}

export async function judgeEvalResult(
  id: string,
  queryId: string,
  vectorId: string,
  label: "relevant" | "not_relevant" | "highly_relevant"
): Promise<void> {
  await post(`/eval/projects/${id}/judge`, { queryId, vectorId, label });
}

/** Label unjudged results with an LLM. Suggestions only -- human labels are
 * never overwritten. Returns a jobId polled via getBenchmarkStatus(). */
export async function autoJudge(
  id: string,
  overwriteExisting = false
): Promise<{ jobId: string }> {
  return post<{ jobId: string }>(`/eval/projects/${id}/auto-judge`, { overwriteExisting });
}

export async function getEvalMetrics(id: string): Promise<EvalMetrics> {
  return asJson<EvalMetrics>(await fetch(url(`/eval/projects/${id}/metrics`)));
}

export async function fetchEvalExport(id: string, format: "json" | "csv"): Promise<string> {
  const target = url(`/eval/projects/${id}/export`);
  target.searchParams.set("format", format);
  const response = await fetch(target);
  if (!response.ok) throw new Error(`Export failed: ${response.status}`);
  return response.text();
}
