import { useQuery, useQueryClient } from "@tanstack/react-query";

import { useBackendModeStore } from "@/lib/api/backend-mode";
import { cloudLogout, getCloudAccount } from "@/lib/api/real-cloud-account";

/**
 * Signed-in Google account, cloud mode only. Query is disabled entirely in
 * desktop mode -- no point polling an endpoint that isn't even the active
 * backend. A 401 (not signed in) resolves to `null`, not an error state:
 * "signed out" is an expected, normal result here, not a fault.
 */
export function useCloudAccount() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const queryClient = useQueryClient();

  const query = useQuery({
    queryKey: ["cloud-account"],
    queryFn: async () => {
      try {
        return await getCloudAccount();
      } catch {
        return null;
      }
    },
    enabled: cloudModeEnabled,
    staleTime: 30_000,
  });

  async function signOut() {
    await cloudLogout();
    await queryClient.invalidateQueries({ queryKey: ["cloud-account"] });
    await queryClient.invalidateQueries({ queryKey: ["drive-connection"] });
  }

  return { account: query.data ?? null, isLoading: query.isLoading, signOut };
}
