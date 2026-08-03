import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { toast } from "sonner";

import { notifyTaskComplete } from "@/lib/notifications";
import {
  getBenchmarkResult,
  getBenchmarkStatus,
  runBenchmark,
  type RunRequest,
} from "@/lib/api/real-benchmark";

const OPERATION_LABELS: Record<string, string> = {
  index: "Indexing",
  score: "Scoring",
  batch: "Batch benchmark",
  build: "Corpus build",
  "auto-judge": "Auto Judge",
  generate: "Query generation",
  retrieve: "Retrieval",
};

interface UseBenchmarkJobOptions {
  /** Called once when a job reaches a terminal state -- used by the corpus
   * evaluation page to refresh the server-derived data a job just changed. */
  onSettled?: (status: "done" | "error") => void;
}

/**
 * Owns one job's lifecycle: start it, poll its status while it runs, and fetch
 * the result once it's done. Only one job runs at a time on the backend (409
 * otherwise), so a single job id is all this tracks.
 *
 * `start` posts to the BEIR /benchmark/run endpoint; `adopt` attaches to a job
 * some other endpoint already created (the corpus-evaluation steps), so both
 * pages share one polling, progress and notification path.
 */
export function useBenchmarkJob(options: UseBenchmarkJobOptions = {}) {
  const [jobId, setJobId] = useState<string | null>(null);

  const start = useMutation({
    mutationFn: runBenchmark,
    onSuccess: (response) => setJobId(response.jobId),
    onError: (error: Error) => toast.error(error.message),
  });

  const status = useQuery({
    queryKey: ["benchmark", "status", jobId],
    queryFn: () => getBenchmarkStatus(jobId as string),
    enabled: jobId !== null,
    // Poll while the job is running; stop once it's done or errored.
    refetchInterval: (query) =>
      query.state.data && query.state.data.status !== "running" ? false : 800,
  });

  const isDone = status.data?.status === "done";

  const result = useQuery({
    queryKey: ["benchmark", "result", jobId],
    queryFn: () => getBenchmarkResult(jobId as string),
    enabled: jobId !== null && isDone,
  });

  const isRunning = start.isPending || status.data?.status === "running";

  // Notify exactly once per job, on the running -> done/error transition.
  // Keyed on jobId so a re-render (or a poll that returns the same terminal
  // state) can't fire it twice.
  const notifiedJobId = useRef<string | null>(null);
  useEffect(() => {
    const current = status.data;
    if (!current || current.status === "running") return;
    if (notifiedJobId.current === current.jobId) return;
    notifiedJobId.current = current.jobId;

    const label = OPERATION_LABELS[current.operation] ?? "Benchmark";
    const elapsed = `${Math.round(current.elapsedSeconds)}s`;
    notifyTaskComplete({
      success: current.status === "done",
      title:
        current.status === "done" ? `${label} complete` : `${label} failed`,
      body:
        current.status === "done"
          ? [current.currentDataset, `finished in ${elapsed}`]
              .filter(Boolean)
              .join(" · ")
          : (current.error ?? "The run stopped with an error."),
    });
    options.onSettled?.(current.status === "done" ? "done" : "error");
    // `options` is intentionally excluded: callers pass an inline object, so
    // depending on it would re-run this on every render and re-notify.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [status.data]);

  return {
    jobId,
    start: (request: RunRequest) => start.mutate(request),
    /** Track a job created by another endpoint (corpus evaluation steps). */
    adopt: (id: string) => setJobId(id),
    status: status.data ?? null,
    result: result.data ?? null,
    isRunning,
    error: status.data?.status === "error" ? status.data.error : null,
  };
}
