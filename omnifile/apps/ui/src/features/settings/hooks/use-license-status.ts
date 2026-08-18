import { useQuery, useQueryClient } from "@tanstack/react-query";

import { getLicenseStatus } from "@/lib/api/real-license";

/**
 * The Omni balance backing indexing quota. Unlike Library's indexed-file
 * count (which polls continuously, since indexing runs in the background)
 * this only changes after a run actually charges Omnis or a key is
 * redeemed -- both are actions this page itself triggers -- so a moderate
 * staleTime with no refetchInterval is enough, same reasoning
 * useCloudAccount gives for its own 30s staleTime.
 */
export function useLicenseStatus(enabled: boolean) {
  const queryClient = useQueryClient();

  const query = useQuery({
    queryKey: ["license-status"],
    queryFn: getLicenseStatus,
    enabled,
    staleTime: 30_000,
  });

  async function refresh() {
    await queryClient.invalidateQueries({ queryKey: ["license-status"] });
  }

  return { balance: query.data ?? null, isLoading: query.isLoading, refresh };
}
