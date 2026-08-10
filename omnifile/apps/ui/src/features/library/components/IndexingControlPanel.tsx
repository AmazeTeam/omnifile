import { useState } from "react";
import { CpuIcon, Loader2Icon, PauseIcon, PlayIcon, SlidersHorizontalIcon } from "lucide-react";

import { Button, buttonVariants } from "@/components/ui/button";
import { Disclosure, DisclosureContent, DisclosureTrigger } from "@/components/ui/disclosure";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { useIndexingControl } from "@/features/library/hooks/use-indexing-control";
import type { IndexingConfig } from "@/lib/api/real-library";
import { cn } from "@/lib/utils";

/** The tunable knobs, with the copy that explains what each one buys you.
 * Bounds come from the server (`maxWorkersPerStage`) so this never enforces a
 * range the backend doesn't. */
const WORKER_FIELDS = [
  {
    key: "extractWorkers" as const,
    label: "Extract",
    hint: "Threads parsing documents",
  },
  {
    key: "imageAnalysisWorkers" as const,
    label: "Images",
    hint: "Concurrent vision-model calls",
  },
  {
    key: "embedWorkers" as const,
    label: "Embed",
    hint: "Usually the bottleneck",
  },
  {
    key: "storeWorkers" as const,
    label: "Store",
    hint: "Keep at 1 to preserve write order",
  },
];

function NumberField({
  id,
  label,
  hint,
  value,
  min,
  max,
  disabled,
  onCommit,
}: {
  id: string;
  label: string;
  hint: string;
  value: number;
  min: number;
  max: number;
  disabled?: boolean;
  onCommit: (n: number) => void;
}) {
  const [error, setError] = useState<string | null>(null);

  return (
    <div className="flex flex-col gap-1">
      <Label htmlFor={id} className="text-xs font-medium text-foreground">
        {label}
      </Label>
      <Input
        id={id}
        type="number"
        min={min}
        max={max}
        defaultValue={value}
        key={value}
        disabled={disabled}
        className="h-8 text-sm"
        onBlur={(e) => {
          const n = Number(e.target.value);
          // Validate before sending, same rule as Settings: an out-of-range
          // value should never cost a round trip to be told it's wrong.
          if (!Number.isInteger(n) || n < min || n > max) {
            setError(`${min}–${max}`);
            return;
          }
          setError(null);
          if (n !== value) onCommit(n);
        }}
      />
      <p
        className={cn(
          "text-[11px] leading-snug",
          error ? "text-destructive" : "text-muted-foreground"
        )}
      >
        {error ? `Must be ${error}` : hint}
      </p>
    </div>
  );
}

/**
 * Engine-wide indexing controls: pause/resume, and the pipeline tuning that
 * decides how fast a run goes.
 *
 * Lives above the source list rather than on a row because it is not per-source
 * — the backend runs one pipeline, and pausing pauses all of it.
 */
export function IndexingControlPanel({ className }: { className?: string }) {
  const {
    status,
    isPaused,
    isActive,
    filesRemaining,
    progress,
    config,
    pause,
    resume,
    isTogglingPause,
    saveConfig,
    isSavingConfig,
  } = useIndexingControl();

  // Idle and running normally: nothing worth a permanent control strip. It
  // appears when there is something to act on — work in flight, or a paused
  // engine the user needs to be able to un-pause.
  const showPauseControls = isActive || isPaused;

  function commit(key: keyof IndexingConfig, n: number) {
    saveConfig({ [key]: n } as Partial<IndexingConfig>);
  }

  return (
    <section
      className={cn(
        // Fully opaque -- bg-card/40 let the app-wide dot-grid show straight
        // through this panel despite sitting above it in stacking order;
        // translucency and an opaque background behind dense content don't
        // mix (docs/DESIGN_PRINCIPLES.md, "never behind dense content").
        "rounded-2xl bg-card shadow-[var(--shadow-sm)]",
        // A real border here, not decorative -- the only visual cue that
        // the pipeline is paused, so it earns the exception DESIGN_
        // PRINCIPLES.md's "Cards" section carves out.
        isPaused && "border border-warning/40",
        className
      )}
    >
      <Disclosure>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2 px-4 py-3">
          <div className="flex min-w-0 flex-1 items-center gap-2.5">
            <span
              className={cn(
                "flex size-7 shrink-0 items-center justify-center rounded-md",
                isPaused
                  ? "bg-warning/15 text-warning"
                  : isActive
                    ? "bg-accent/15 text-accent"
                    : "bg-muted text-muted-foreground"
              )}
            >
              <CpuIcon className="size-4" aria-hidden="true" />
            </span>
            <div className="min-w-0 flex-1">
              <p className="text-sm font-semibold text-foreground">
                {isPaused ? "Indexing paused" : isActive ? "Indexing" : "Indexing idle"}
              </p>
              <p className="truncate text-[11px] text-muted-foreground">
                {isPaused
                  ? "In-flight files finished; nothing new is being picked up."
                  : isActive
                    ? [
                        status?.currentStage ?? "Working",
                        status?.currentFile ? fileNameOf(status.currentFile) : null,
                        filesRemaining > 0
                          ? `${filesRemaining.toLocaleString()} file${filesRemaining === 1 ? "" : "s"} remaining`
                          : null,
                      ]
                        .filter(Boolean)
                        .join(" · ")
                    : "Nothing queued right now."}
              </p>
              {isActive && progress !== undefined && (
                <Progress value={progress * 100} className="mt-1.5 h-1" />
              )}
            </div>
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {showPauseControls &&
              (isPaused ? (
                <Button size="sm" onClick={resume} disabled={isTogglingPause}>
                  {isTogglingPause ? (
                    <Loader2Icon className="animate-spin" aria-hidden="true" />
                  ) : (
                    <PlayIcon aria-hidden="true" />
                  )}
                  Resume
                </Button>
              ) : (
                <Button size="sm" variant="outline" onClick={pause} disabled={isTogglingPause}>
                  {isTogglingPause ? (
                    <Loader2Icon className="animate-spin" aria-hidden="true" />
                  ) : (
                    <PauseIcon aria-hidden="true" />
                  )}
                  Pause
                </Button>
              ))}
            <DisclosureTrigger className={buttonVariants({ variant: "ghost", size: "sm" })}>
              <SlidersHorizontalIcon aria-hidden="true" />
              Settings
            </DisclosureTrigger>
          </div>
        </div>

        <DisclosureContent className="border-t border-border/60 px-4 py-3">
          {config ? (
            <>
              <div className="mb-3 flex items-center justify-between gap-2">
                <p className="text-[0.68rem] font-semibold tracking-wide text-muted-foreground uppercase">
                  Pipeline workers
                </p>
                {isSavingConfig && (
                  <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
                    <Loader2Icon className="size-3 animate-spin" aria-hidden="true" />
                    Saving
                  </span>
                )}
              </div>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {WORKER_FIELDS.map((f) => (
                  <NumberField
                    key={f.key}
                    id={`indexing-${f.key}`}
                    label={f.label}
                    hint={f.hint}
                    value={config[f.key]}
                    min={1}
                    max={config.maxWorkersPerStage}
                    disabled={isActive}
                    onCommit={(n) => commit(f.key, n)}
                  />
                ))}
              </div>

              <div className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
                <NumberField
                  id="indexing-embedBatchSize"
                  label="Batch size"
                  hint="Chunks per embedding call"
                  value={config.embedBatchSize}
                  min={1}
                  max={config.maxEmbedBatchSize}
                  disabled={isActive}
                  onCommit={(n) => commit("embedBatchSize", n)}
                />
              </div>

              <p className="mt-3 text-[11px] leading-snug text-muted-foreground">
                {isActive ? (
                  <>
                    Locked while indexing — thread counts are fixed when the pipeline starts. Pause
                    or wait for the run to finish to change them.
                  </>
                ) : (
                  <>Applies to the next indexing run. Affects speed only, never results.</>
                )}
              </p>
              <p className="mt-1 text-[11px] text-muted-foreground">
                Embedding model: <span className="font-mono">{config.embeddingModel}</span> — fixed,
                because changing it would invalidate every stored vector.
              </p>
            </>
          ) : (
            <p className="text-xs text-muted-foreground">Loading settings…</p>
          )}
        </DisclosureContent>
      </Disclosure>
    </section>
  );
}

function fileNameOf(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path;
}
