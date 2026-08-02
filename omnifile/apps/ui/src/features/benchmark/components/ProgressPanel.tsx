import { CheckIcon, Loader2Icon } from "lucide-react";

import { StatusBadge } from "@/components/shared/status-badge";
import { Progress } from "@/components/ui/progress";
import { Stat } from "@/features/benchmark/components/primitives";
import { formatDuration } from "@/features/benchmark/lib/format";
import type { BenchmarkStatus } from "@/lib/api/real-benchmark";
import { cn } from "@/lib/utils";

/** The phases a run moves through, in order, per operation. */
const PHASES: Record<string, string[]> = {
  index: ["downloading", "preparing", "indexing"],
  score: ["downloading", "building retriever", "scoring"],
  batch: ["downloading", "preparing", "indexing", "building retriever", "scoring"],
};

const PHASE_LABELS: Record<string, string> = {
  downloading: "Load dataset",
  preparing: "Prepare corpus",
  indexing: "Index",
  "building retriever": "Build retriever",
  scoring: "Score",
};

export function ProgressPanel({ status }: { status: BenchmarkStatus }) {
  const running = status.status === "running";
  const done = status.status === "done";
  const failed = status.status === "error";

  const percent =
    status.total > 0 ? Math.min(100, Math.round((status.current / status.total) * 100)) : 0;

  const phases = PHASES[status.operation] ?? [];
  const phaseIndex = phases.indexOf(status.phase);

  return (
    <div className="flex flex-col gap-3">
      {/* Phase timeline -- makes the long, uncountable setup steps legible
          instead of looking like a frozen bar. */}
      {phases.length > 0 && (
        <ol className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
          {phases.map((phase, index) => {
            const isCurrent = phase === status.phase && running;
            const isPast = done || (phaseIndex >= 0 && index < phaseIndex);
            return (
              <li key={phase} className="flex items-center gap-1.5">
                <span
                  className={cn(
                    "flex items-center gap-1 rounded-full px-2 py-0.5 text-[0.68rem] font-medium transition-colors duration-base",
                    isCurrent && "bg-primary/10 text-primary",
                    isPast && "text-success",
                    !isCurrent && !isPast && "text-muted-foreground/60"
                  )}
                >
                  {isCurrent && <Loader2Icon className="size-3 animate-spin" aria-hidden="true" />}
                  {isPast && <CheckIcon className="size-3" aria-hidden="true" />}
                  {PHASE_LABELS[phase] ?? phase}
                </span>
                {index < phases.length - 1 && (
                  <span aria-hidden="true" className="text-muted-foreground/30">
                    ›
                  </span>
                )}
              </li>
            );
          })}
        </ol>
      )}

      {/* Batch: which dataset of how many */}
      {status.datasetsTotal > 0 && (
        <div className="flex items-center justify-between gap-3 rounded-md border border-border/50 bg-background/60 px-3 py-1.5">
          <span className="text-xs text-muted-foreground">
            Dataset{" "}
            <span className="font-mono font-medium text-foreground tabular-nums">
              {Math.min(status.datasetsDone + (running ? 1 : 0), status.datasetsTotal)}/
              {status.datasetsTotal}
            </span>
            {status.currentDataset && (
              <> · <span className="font-medium text-foreground">{status.currentDataset}</span></>
            )}
          </span>
          <StatusBadge tone={failed ? "danger" : done ? "success" : "brand"} pulse={running}>
            {status.status}
          </StatusBadge>
        </div>
      )}

      {/* The bar. Indeterminate while a phase has no countable units, so it
          never sits at a misleading 0%. */}
      {status.indeterminate ? (
        // Indeterminate: a pulsing full-width track (built-in animate-pulse --
        // no custom keyframes needed) reads as "working, duration unknown",
        // unlike a determinate bar frozen at 0%.
        <div
          className="h-1.5 w-full overflow-hidden rounded-full bg-muted"
          role="progressbar"
          aria-label={`${status.phase} (in progress)`}
        >
          <div className="h-full w-full animate-pulse rounded-full bg-primary/60" />
        </div>
      ) : (
        <Progress
          value={done ? 100 : percent}
          className="h-1.5"
          aria-label={`${status.phase} progress`}
        />
      )}

      <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
        <Stat
          label="Progress"
          tone="accent"
          value={
            status.indeterminate
              ? "working…"
              : status.total > 0
                ? `${percent}%`
                : done
                  ? "100%"
                  : "—"
          }
        />
        <Stat
          label={status.phase === "scoring" ? "Queries" : "Documents"}
          value={
            status.total > 0
              ? `${status.current.toLocaleString()}/${status.total.toLocaleString()}`
              : "—"
          }
        />
        <Stat label="Elapsed" value={formatDuration(status.elapsedSeconds)} />
        <Stat
          label={status.docsPerSec > 0 ? "Throughput" : "ETA"}
          value={
            status.docsPerSec > 0
              ? `${status.docsPerSec.toFixed(1)}/s`
              : status.etaSeconds != null && running
                ? formatDuration(status.etaSeconds)
                : "—"
          }
        />
      </div>

      {status.error && (
        <p className="rounded-md bg-destructive/10 px-3 py-2 text-xs text-destructive">
          {status.error}
        </p>
      )}

      {status.log.length > 0 && (
        <details className="group" open={running}>
          <summary className="cursor-pointer text-xs text-muted-foreground select-none hover:text-foreground">
            Activity log ({status.log.length})
          </summary>
          <pre className="mt-1.5 max-h-36 overflow-y-auto rounded-md bg-muted/50 p-2.5 font-mono text-[0.68rem] leading-relaxed whitespace-pre-wrap text-muted-foreground">
            {status.log.slice(-40).join("\n")}
          </pre>
        </details>
      )}
    </div>
  );
}
