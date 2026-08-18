import { useState } from "react";
import {
  CpuIcon,
  InfoIcon,
  Loader2Icon,
  PauseIcon,
  PlayIcon,
  SlidersHorizontalIcon,
} from "lucide-react";

import { Button, buttonVariants } from "@/components/ui/button";
import { Disclosure, DisclosureContent, DisclosureTrigger } from "@/components/ui/disclosure";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Progress } from "@/components/ui/progress";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { useIndexingControl } from "@/features/library/hooks/use-indexing-control";
import type { IndexingConfig } from "@/lib/api/real-library";
import { cn } from "@/lib/utils";

/** The tunable knobs, with the copy that explains what each one buys you --
 * except Extract, deliberately: "parses documents" is already implied by
 * the field's own name/section, so it's the one field with no `hint` at
 * all (not even a tooltip) rather than explaining the obvious. Bounds come
 * from the server (`maxWorkersPerStage`) so this never enforces a range
 * the backend doesn't. */
type WorkerFieldKey = "extractWorkers" | "imageAnalysisWorkers" | "embedWorkers" | "storeWorkers";

const WORKER_FIELDS: { key: WorkerFieldKey; label: string; hint?: string }[] = [
  { key: "extractWorkers", label: "Extract" },
  { key: "imageAnalysisWorkers", label: "Images", hint: "Concurrent vision-model calls" },
  { key: "embedWorkers", label: "Embed", hint: "Usually the bottleneck" },
  { key: "storeWorkers", label: "Store", hint: "Keep at 1 to preserve write order" },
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
  /** Omitted entirely for a field that needs no explanation (Extract). When
   * present, renders as an info icon after the label, invisible until the
   * label is hovered/focused (same reveal as Settings' Field --
   * SettingsPage.tsx). The Tooltip's own trigger is the icon alone, not the
   * whole label: Radix positions a tooltip relative to whatever element is
   * its trigger, so wrapping the full label made the tooltip appear to
   * point at wherever the label's text happened to be widest, not at the
   * icon a user actually hovered. Scoping the trigger to just the icon
   * makes the tooltip visibly anchor to it. */
  hint?: string;
  value: number;
  min: number;
  max: number;
  disabled?: boolean;
  onCommit: (n: number) => void;
}) {
  const [error, setError] = useState<string | null>(null);

  function handleBlur(e: React.FocusEvent<HTMLInputElement>) {
    const n = Number(e.target.value);
    // Validate before sending, same rule as Settings: an out-of-range
    // value should never cost a round trip to be told it's wrong.
    if (!Number.isInteger(n) || n < min || n > max) {
      setError(`${min}–${max}`);
      return;
    }
    setError(null);
    if (n !== value) onCommit(n);
  }

  return (
    // w-fit: exactly as wide as the label (icon included) or the input,
    // whichever is wider -- never stretched to fill a grid column, which is
    // what made the boxes below feel far wider than a 1-3 digit value needs.
    <div className="flex w-fit flex-col gap-1">
      {hint ? (
        <Label
          htmlFor={id}
          // pl-2.5 matches Input's own px-2.5 below: without it, the label
          // word sits flush at this block's left edge while the digit
          // inside the input sits ~10px in from the input's own left edge
          // (its padding) -- two different starting x's stacked on top of
          // each other. This nudges the label to start at the same x the
          // digit does, so both read as one aligned column.
          className="group w-fit items-center gap-1.5 pt-1.5 pl-2.5 text-xs font-medium text-foreground"
        >
          {label}
          <Tooltip>
            <TooltipTrigger asChild>
              <InfoIcon
                aria-label="More info"
                className="size-3 shrink-0 cursor-default opacity-0 transition-opacity duration-fast ease-standard group-hover:opacity-60 group-focus-within:opacity-60"
              />
            </TooltipTrigger>
            <TooltipContent side="top" className="max-w-56 text-left text-[11px] leading-snug">
              {hint}
            </TooltipContent>
          </Tooltip>
        </Label>
      ) : (
        <Label htmlFor={id} className="pt-1.5 pl-2.5 text-xs font-medium text-foreground">
          {label}
        </Label>
      )}
      <Input
        id={id}
        type="number"
        min={min}
        max={max}
        defaultValue={value}
        key={value}
        disabled={disabled}
        // w-20: these fields hold at most 3 digits (batch size's own bound
        // is 512) -- the base Input's own w-full stretched every box to its
        // full grid-cell width for a field nobody types more than a couple
        // characters into.
        className="h-8 w-20 text-sm"
        onBlur={handleBlur}
      />
      {error && (
        <p className="pl-2.5 text-[11px] leading-snug text-destructive">{`Must be ${error}`}</p>
      )}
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
              {/* Label-left, controls-right, on one row -- not stacked. The
                  fields column starts right after "Pipeline tuning" (a
                  flexbox neighbour, not a guessed pixel offset) and is
                  capped at max-w-xl so it stays a compact, deliberate block
                  short of the panel's far right edge rather than a full-
                  width strip of five small boxes with acres of dead space
                  strung out between them and nothing past the last one. */}
              <div className="flex flex-wrap items-start gap-x-6 gap-y-3">
                <div className="flex shrink-0 items-center gap-2 pt-1">
                  <p className="text-[0.68rem] font-semibold tracking-wide text-muted-foreground uppercase">
                    Pipeline tuning
                  </p>
                  {isSavingConfig && (
                    <span className="flex items-center gap-1 text-[11px] text-muted-foreground">
                      <Loader2Icon className="size-3 animate-spin" aria-hidden="true" />
                      Saving
                    </span>
                  )}
                </div>

                <div className="flex max-w-xl flex-1 flex-wrap items-start gap-x-6 gap-y-4">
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
              </div>

              {/* Only shown once it's actually true and actionable: while
                  indexing, this is the real (and non-obvious) reason every
                  field above is disabled. */}
              {isActive && (
                <p className="mt-3 text-[11px] leading-snug text-muted-foreground">
                  Locked while indexing — thread counts are fixed when the pipeline starts. Pause
                  or wait for the run to finish to change them.
                </p>
              )}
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
