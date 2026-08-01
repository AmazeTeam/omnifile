import { useBackendModeStore } from "@/lib/api/backend-mode";
import { useCloudIndex } from "./use-cloud-index";
import { useLibrary } from "./use-library";

/**
 * "Is there anything to search/ask over" -- desktop's real answer is
 * useLibrary()'s sources (the same persisted store Library itself renders,
 * NOT apiClient.listSources(), which is permanently fixture-backed and
 * never reflects real state -- see lib/api/index.ts's own comment on why
 * that stayed a mock). Cloud's real answer is useCloudIndex()'s status.
 * Shared here so Search and Ask can't drift on what "nothing indexed"
 * means between the two.
 */
export function useHasIndexedContent(): { hasContent: boolean; isLoading: boolean } {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const { sources } = useLibrary();
  const cloud = useCloudIndex();

  if (cloudModeEnabled) {
    const done = cloud.status?.counts?.done ?? 0;
    return { hasContent: done > 0, isLoading: cloud.isLoadingStatus };
  }
  return { hasContent: sources.length > 0, isLoading: false };
}
