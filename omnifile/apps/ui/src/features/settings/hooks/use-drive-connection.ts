import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useBackendModeStore } from "@/lib/api/backend-mode";
import { connectDriveFolder, getDriveConnection } from "@/lib/api/real-cloud-account";
import { useCloudAccount } from "./use-cloud-account";

/**
 * The single connected Drive folder, cloud mode only. Enabled only once
 * signed in -- /drive/status 401s otherwise, which isn't a fault worth
 * showing, just "nothing to check yet".
 */
export function useDriveConnection() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const { account } = useCloudAccount();
  const queryClient = useQueryClient();

  const query = useQuery({
    queryKey: ["drive-connection"],
    queryFn: getDriveConnection,
    enabled: cloudModeEnabled && account !== null,
    staleTime: 10_000,
  });

  const mutation = useMutation({
    mutationFn: (folderLink: string) => connectDriveFolder(folderLink),
    onSuccess: (connection) => {
      queryClient.setQueryData(["drive-connection"], connection);
    },
  });

  return {
    connection: query.data ?? null,
    isLoading: query.isLoading,
    connectFolder: mutation.mutateAsync,
    isConnecting: mutation.isPending,
    connectError: mutation.error instanceof Error ? mutation.error.message : null,
  };
}
