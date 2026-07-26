import { useState } from "react";

import { analyzeCloudOrganization, type OrganizeFolder } from "@/lib/api/real-organize";
import { runPlatformAction } from "@/lib/platform-action";

/**
 * Cloud's Organization view: same read-only clustering as desktop's (see
 * real-organize.ts), one call instead of one-per-source since cloud only
 * ever has the one connected Drive folder. Session-only state, not
 * persisted -- same reasoning as desktop's LibraryPage: re-analyze after a
 * re-index rather than showing a stale tree.
 */
export function useCloudOrganize() {
  const [folders, setFolders] = useState<OrganizeFolder[] | null>(null);
  const [analyzing, setAnalyzing] = useState(false);

  async function runAnalysis() {
    setAnalyzing(true);
    try {
      await runPlatformAction(async () => {
        const result = await analyzeCloudOrganization();
        setFolders(result.folders);
      }, "analyze organization");
    } finally {
      setAnalyzing(false);
    }
  }

  return { folders, analyzing, runAnalysis };
}
