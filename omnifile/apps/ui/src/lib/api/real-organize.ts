import { getApiBaseUrl } from "./backend-mode";

/**
 * apps/api/routes/organize.py's real surface -- desktop only (Library's
 * Organization view). Runs the LangGraph organization agent's plan() step
 * and returns the proposed clusters; moves nothing on disk (see the route's
 * own docstring). No approve/execute/undo wiring here on purpose -- the
 * Organization view is a read-only semantic tree, not the agent's full
 * plan-approve-execute workflow.
 */

export interface OrganizeFile {
  path: string;
  name: string;
}

export interface OrganizeFolder {
  name: string;
  rationale: string;
  files: OrganizeFile[];
}

export interface OrganizeResult {
  folders: OrganizeFolder[];
  warnings: string[];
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
