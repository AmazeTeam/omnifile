import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { useDriveConnection } from "@/features/settings/hooks/use-drive-connection";
import { useBackendModeStore } from "@/lib/api/backend-mode";
import { cancelCloudIndex, getCloudIndexStatus, startCloudIndex } from "@/lib/api/real-cloud-index";

/**
 * Cloud mode's indexing: always the one Drive folder connected in Settings
 * (no path argument, no folder picker) -- see real-cloud-index.ts. Polls via
 * TanStack Query's refetchInterval (stops itself once `active` goes false),
 * same self-stopping-poll shape as desktop's useLibrary, just expressed with
 * Query instead of a manual setInterval.
 */
export function useCloudIndex() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const { connection } = useDriveConnection();
  const queryClient = useQueryClient();

  const statusQuery = useQuery({
    queryKey: ["cloud-index-status"],
    queryFn: getCloudIndexStatus,
    enabled: cloudModeEnabled && !!connection?.connected,
    refetchInterval: (query) => (query.state.data?.active ? 1500 : false),
  });

  const startedAtRef = useRef<number | null>(null);
  const [elapsedMs, setElapsedMs] = useState(0);

  useEffect(() => {
    if (!statusQuery.data?.active) return;
    const tick = setInterval(() => {
      if (startedAtRef.current !== null) setElapsedMs(Date.now() - startedAtRef.current);
    }, 1000);
    return () => clearInterval(tick);
  }, [statusQuery.data?.active]);

  const startMutation = useMutation({
    mutationFn: async () => {
      startedAtRef.current = Date.now();
      setElapsedMs(0);
      return startCloudIndex();
    },
    onSuccess: (status) => {
      queryClient.setQueryData(["cloud-index-status"], status);
    },
  });

  // Drains rather than kills (see real-cloud-index.ts) -- can take a few
  // seconds under real VLM load, same reason desktop's cancel-and-remove
  // shows a busy state rather than assuming an instant stop.
  const cancelMutation = useMutation({
    mutationFn: cancelCloudIndex,
    onSuccess: (status) => {
      queryClient.setQueryData(["cloud-index-status"], status);
    },
  });

  return {
    connection,
    status: statusQuery.data ?? null,
    isLoadingStatus: statusQuery.isLoading,
    startIndex: startMutation.mutateAsync,
    isStarting: startMutation.isPending,
    startError: startMutation.error instanceof Error ? startMutation.error.message : null,
    cancelIndex: cancelMutation.mutateAsync,
    isCancelling: cancelMutation.isPending,
    cancelError: cancelMutation.error instanceof Error ? cancelMutation.error.message : null,
    elapsedMs,
  };
}
