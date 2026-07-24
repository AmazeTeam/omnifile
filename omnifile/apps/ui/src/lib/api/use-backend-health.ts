import { useQuery } from "@tanstack/react-query";

import { apiClient } from "./index";

/**
 * The one live (if mock-backed) data flow wired into the shell -- proof
 * that TanStack Query, the API boundary, and the UI actually connect end to
 * end. Used by NavRail's status strip.
 */
export function useBackendHealth() {
  return useQuery({
    queryKey: ["backend-health"],
    queryFn: () => apiClient.getBackendHealth(),
    staleTime: 30_000,
  });
}
