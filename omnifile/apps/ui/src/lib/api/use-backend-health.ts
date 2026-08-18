import { useQuery } from "@tanstack/react-query";

import { apiClient } from "./index";

/**
 * The one live (if mock-backed) data flow wired into the shell -- proof
 * that TanStack Query, the API boundary, and the UI actually connect end to
 * end. Used by NavRail's status strip.
 *
 * Polls every second while unreachable, then stops: the frontend is meant to
 * launch immediately, before the backend has necessarily finished its own
 * (now-backgrounded, see local_embedding.py) startup -- see start.py, which
 * launches both concurrently rather than waiting on the backend first. Without
 * fast polling here, "Backend unavailable" (NavRail.tsx) would sit stale for
 * up to staleTime before ever re-checking, so the badge wouldn't clear on its
 * own once the backend actually comes up. Once reachable, falls back to
 * staleTime-driven refetching -- no need to keep hammering /health once
 * connected.
 */
export function useBackendHealth() {
  return useQuery({
    queryKey: ["backend-health"],
    queryFn: () => apiClient.getBackendHealth(),
    staleTime: 30_000,
    refetchInterval: (query) => (query.state.data?.reachable ? false : 1_000),
  });
}
