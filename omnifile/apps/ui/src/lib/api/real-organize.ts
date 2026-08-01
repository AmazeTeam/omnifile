import { getApiBaseUrl, getFetchCredentials } from "./backend-mode";

/**
 * apps/api/routes/organize.py's (desktop) and apps/api_cloud/routes/
 * organize.py's (cloud) real surface, for Library's Organization view. Runs
 * the LangGraph organization agent's plan() step and returns the proposed
 * clusters; moves nothing on disk (see either route's own docstring). No
 * approve/execute/undo wiring here on purpose -- the Organization view is a
 * read-only semantic tree, not the agent's full plan-approve-execute
 * workflow.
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
