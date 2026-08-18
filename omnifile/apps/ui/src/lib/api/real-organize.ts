import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";

/**
 * apps/api/routes/organize.py's (desktop) and apps/api_cloud/routes/
 * organize.py's (cloud) real surface, for Library's Organization view. Runs
 * the LangGraph organization agent's plan() step and returns the proposed
 * clusters; moves nothing on disk (see either route's own docstring).
 *
 * Analysis alone changes nothing: applyOrganization performs the moves the
 * plan implies, and undoOrganization reverses them from the execution
 * journal. Both are desktop-only -- they act on a local filesystem, which
 * cloud tenants do not have, so cloud stays analysis-only.
 *
 * Desktop can have multiple Library sources, so it POSTs an explicit path
 * per source (analyzeOrganization). Cloud only ever has the one connected
 * Drive folder, resolved server-side from the tenant's own last-indexed
 * download -- no path to send (analyzeCloudOrganization).
 */

export interface OrganizeFile {
  path: string;
  name: string;
}

/** How strongly the evidence supported a grouping. */
export type OrganizeConfidence = "high" | "medium" | "low" | "unknown";

export interface OrganizeFolder {
  /** This node's own label ("Computer Vision"). */
  name: string;
  /** Its full relative location ("AI/Computer Vision") -- a stable React key. */
  path: string;
  rationale: string;
  confidence: OrganizeConfidence;
  files: OrganizeFile[];
  children: OrganizeFolder[];
  /** Files here plus everything below, so a collapsed row shows a real count. */
  totalFiles: number;
}

/**
 * A file the plan deliberately left alone. `skipped` means it is already filed
 * correctly; `review` means the evidence was too weak to act on. Both are shown
 * -- "we looked at this and chose to leave it" and "we did not look at this"
 * are very different things to say about someone's files.
 */
export interface OrganizeReviewItem {
  src: string;
  dst: string;
  reason: string;
  category: string | null;
  confidence: OrganizeConfidence;
  status: "review" | "skipped";
}

/** Run observability. Counts only -- never filenames or document content. */
export interface OrganizeMetrics {
  llmCalls?: number;
  retries?: number;
  batchSplits?: number;
  rateLimited?: number;
  requestsTooLarge?: number;
  truncatedReplies?: number;
  malformedReplies?: number;
  failedBatches?: number;
  promptTokens?: number;
  completionTokens?: number;
  llmSeconds?: number;
}

export interface OrganizeSummary {
  filesScanned: number;
  foldersProposed: number;
  moves: number;
  highConfidence: number;
  needsReview: number;
  alreadyFiled: number;
  /** Absent on cloud, which is plan-only and returns the shared shape. */
  metrics?: OrganizeMetrics;
}

export interface OrganizeResult {
  folders: OrganizeFolder[];
  warnings: string[];
  review?: OrganizeReviewItem[];
  summary?: OrganizeSummary;
  /**
   * Handle for approving this analysis (desktop only; absent on cloud).
   *
   * The plan is paused server-side at the agent's approval interrupt and can
   * only be resumed by id, so this is what makes Apply possible. It does not
   * survive an API restart -- treat a 404 from apply as "analyse again".
   */
  planId?: string;
}

/** One file the apply/undo step acted on, or tried to. */
export interface OrganizeMove {
  src: string;
  dst: string;
  reason: string;
  error?: string | null;
}

export interface OrganizeApplyResult {
  moved: OrganizeMove[];
  skipped: OrganizeMove[];
  failed: OrganizeMove[];
  summary: string;
  /** False once there is nothing journalled left to reverse. */
  canUndo: boolean;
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

export async function analyzeOrganization(path: string): Promise<OrganizeResult> {
  const response = await fetch(new URL("/organize", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ path }),
  });
  return asJson<OrganizeResult>(response);
}

/**
 * Perform the moves an analysed plan proposes. This is the only call here
 * that touches the user's files, and it is why analysis returns a planId
 * rather than the UI re-sending the tree: the server applies the plan it
 * computed, so what gets moved is exactly what was shown.
 */
export async function applyOrganization(planId: string): Promise<OrganizeApplyResult> {
  const response = await fetch(new URL("/organize/apply", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ planId }),
  });
  return asJson<OrganizeApplyResult>(response);
}

/** Put the files back where they were, from the execution journal. */
export async function undoOrganization(planId: string): Promise<OrganizeApplyResult> {
  const response = await fetch(new URL("/organize/undo", getApiBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ planId }),
  });
  return asJson<OrganizeApplyResult>(response);
}

/** Cloud: no path -- always the signed-in tenant's own connected Drive
 * folder, resolved server-side from their most recent index. Fails (400) if
 * nothing has been indexed yet, same as any other tenant-scoped cloud route. */
export async function analyzeCloudOrganization(): Promise<OrganizeResult> {
  const response = await fetch(new URL("/organize", getApiBaseUrl()), {
    method: "POST",
    credentials: getFetchCredentials(),
  });
  return asJson<OrganizeResult>(response);
}
