import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { toast } from "sonner";

import { completedFrom, totalFrom } from "@/features/library/lib/progress";
import {
  getIndexStatus,
  getIndexingConfig,
  pauseIndexing,
  resumeIndexing,
  updateIndexingConfig,
  type IndexingConfig,
} from "@/lib/api/real-library";

/**
 * Pause/resume and pipeline tuning for the indexing engine.
 *
 * Separate from useLibrary(): that hook owns per-*source* lifecycle (add,
 * queue, remove) and only polls while a source it started is running. Pause is
 * engine-wide admission control — it applies to whatever the pipeline is doing,
 * including a run this client did not start — so it reads the engine's own
 * state rather than any source row.
 */
export function useIndexingControl() {
  const queryClient = useQueryClient();

  const status = useQuery({
    queryKey: ["index-control-status"],
    queryFn: getIndexStatus,
    refetchInterval: 2000,
  });

  const config = useQuery({
    queryKey: ["indexing-config"],
    queryFn: getIndexingConfig,
    // Only changes when this UI changes it; no need to poll.
    staleTime: Infinity,
  });

  function invalidateStatus() {
    void queryClient.invalidateQueries({ queryKey: ["index-control-status"] });
    void queryClient.invalidateQueries({ queryKey: ["index-file-count"] });
  }

  const pause = useMutation({
    mutationFn: pauseIndexing,
    onSuccess: invalidateStatus,
    onError: (err: Error) => toast.error("Couldn't pause indexing", { description: err.message }),
  });

  const resume = useMutation({
    mutationFn: resumeIndexing,
    onSuccess: invalidateStatus,
    onError: (err: Error) => toast.error("Couldn't resume indexing", { description: err.message }),
  });

  const saveConfig = useMutation({
    mutationFn: (patch: Partial<IndexingConfig>) => updateIndexingConfig(patch),
    onSuccess: (saved) => {
      queryClient.setQueryData(["indexing-config"], saved);
      toast.success("Indexing settings saved", {
        description: "Applies to the next indexing run.",
      });
    },
    // The 409 while a run is active carries a genuinely useful message
    // ("Pause or wait for it to finish"), so surface it rather than a generic
    // failure line.
    onError: (err: Error) =>
      toast.error("Couldn't save indexing settings", { description: err.message }),
  });

  // Same formula use-library.ts already uses for per-source progress: `total`
  // takes the max of the transient jobs-buffer sum and `enqueued` (the one
  // field CLAUDE.md's own onboarding notes as reliable even once housekeeping
  // has pruned `counts`) so a fully-pruned buffer never reads as "0 total,
  // 100% done" mid-run.
  const completed = status.data ? completedFrom(status.data.counts) : 0;
  const total = status.data
    ? Math.max(totalFrom(status.data.counts), status.data.enqueued, completed)
    : 0;

  return {
    status: status.data,
    isPaused: status.data?.paused ?? false,
    isActive: status.data?.active ?? false,
    filesRemaining: Math.max(total - completed, 0),
    progress: total > 0 ? completed / total : undefined,
    config: config.data,
    isLoadingConfig: config.isLoading,
    pause: () => pause.mutate(),
    resume: () => resume.mutate(),
    isTogglingPause: pause.isPending || resume.isPending,
    saveConfig: (patch: Partial<IndexingConfig>) => saveConfig.mutate(patch),
    isSavingConfig: saveConfig.isPending,
  };
}
