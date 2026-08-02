import { CheckCircle2Icon, CircleDashedIcon } from "lucide-react";

import { cn } from "@/lib/utils";
import type { BenchmarkDataset } from "@/lib/api/real-benchmark";

/**
 * Dataset selection as a row of cards rather than a dropdown: there are only a
 * few datasets, and each carries state worth seeing at a glance (indexed or
 * not, corpus size, its own isolated database). A <select> would hide all of
 * that behind an interaction.
 */
export function DatasetPicker({
  datasets,
  selected,
  onSelect,
  disabled,
}: {
  datasets: BenchmarkDataset[];
  selected: string;
  onSelect: (name: string) => void;
  disabled?: boolean;
}) {
  return (
    <div
      role="radiogroup"
      aria-label="Benchmark dataset"
      className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3"
    >
      {datasets.map((dataset) => {
        const isSelected = dataset.name === selected;
        return (
          <button
            key={dataset.name}
            type="button"
            role="radio"
            aria-checked={isSelected}
            disabled={disabled}
            onClick={() => onSelect(dataset.name)}
            className={cn(
              "flex flex-col gap-1.5 rounded-md border p-3 text-left transition-colors duration-fast",
              "focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
              "disabled:pointer-events-none disabled:opacity-50",
              isSelected
                ? "border-primary/50 bg-primary/5 ring-1 ring-primary/20"
                : "border-border/60 hover:border-border hover:bg-muted/40"
            )}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="truncate text-sm font-semibold text-foreground">{dataset.name}</span>
              {dataset.indexed ? (
                <span className="flex shrink-0 items-center gap-1 text-[0.68rem] font-medium text-success">
                  <CheckCircle2Icon className="size-3" aria-hidden="true" />
                  Indexed
                </span>
              ) : (
                <span className="flex shrink-0 items-center gap-1 text-[0.68rem] text-muted-foreground">
                  <CircleDashedIcon className="size-3" aria-hidden="true" />
                  Not indexed
                </span>
              )}
            </div>

            <p className="line-clamp-2 text-[0.7rem] leading-snug text-muted-foreground">
              {dataset.note}
            </p>

            <div className="mt-auto flex items-center justify-between gap-2 pt-1 text-[0.68rem] text-muted-foreground">
              <span className="font-mono tabular-nums">
                {(dataset.indexed && dataset.n_docs ? dataset.n_docs : dataset.docs).toLocaleString()} docs
              </span>
              <code className="truncate font-mono text-[0.62rem] text-muted-foreground/70">
                {dataset.dbName}
              </code>
            </div>
          </button>
        );
      })}
    </div>
  );
}
