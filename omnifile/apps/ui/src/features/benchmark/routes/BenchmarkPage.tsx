import { useState } from "react";
import { FlaskConicalIcon } from "lucide-react";

import { EmptyState } from "@/components/shared/empty-state";
import { CorpusEvalPanel } from "@/features/benchmark/corpus/CorpusEvalPanel";
import { StandardBenchmarkPanel } from "@/features/benchmark/standard/StandardBenchmarkPanel";
import { useBackendModeStore } from "@/lib/api/backend-mode";
import { cn } from "@/lib/utils";

/**
 * Retrieval evaluation, hosting two distinct tools:
 *
 *   Standard Benchmarks -- public BEIR datasets, scored automatically against
 *   published relevance judgments. Answers "how does our retrieval compare?"
 *
 *   Corpus Evaluation -- the user's own documents, with generated queries and
 *   their own relevance judgments. Answers "how well does it work on MY data?"
 *
 * Each panel owns its own state and jobs; this page is just the frame and the
 * switcher. Test mode only (see lib/benchmark.ts) and Desktop mode only.
 */
const MODES = [
  {
    id: "standard" as const,
    label: "Standard Benchmarks",
    hint: "Public BEIR datasets, scored automatically",
  },
  {
    id: "corpus" as const,
    label: "Corpus Evaluation",
    hint: "Your own documents, judged by you",
  },
];

export function BenchmarkPage() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const [mode, setMode] = useState<"standard" | "corpus">("standard");

  if (cloudModeEnabled) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState
          className="max-w-md"
          title="Evaluation is a Desktop-mode tool"
          description="Retrieval evaluation runs against the local backend and its own isolated databases. Switch to Desktop mode in Settings to use it."
        />
      </div>
    );
  }

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <header className="sticky top-0 z-10 flex items-center gap-2.5 border-b border-border/60 bg-background/95 px-6 py-3 backdrop-blur">
        <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-primary/10 text-primary">
          <FlaskConicalIcon className="size-4" aria-hidden="true" />
        </span>
        <div>
          <h1 className="text-sm font-semibold text-foreground">Retrieval Evaluation</h1>
          <p className="text-xs text-muted-foreground">Test mode</p>
        </div>
      </header>

      <div className="flex flex-col gap-3 p-6">
        {/* Two distinct tools, not two views of one -- a segmented control
            keeps both (and their purposes) visible instead of hiding one
            behind a dropdown. */}
        <div
          role="tablist"
          aria-label="Evaluation tool"
          className="flex gap-1 rounded-lg border border-border/60 bg-muted/30 p-1"
        >
          {MODES.map((option) => {
            const active = mode === option.id;
            return (
              <button
                key={option.id}
                type="button"
                role="tab"
                aria-selected={active}
                onClick={() => setMode(option.id)}
                className={cn(
                  "flex-1 rounded-md px-3 py-1.5 text-left transition-colors duration-fast",
                  "focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
                  active ? "bg-background shadow-sm" : "hover:bg-background/50"
                )}
              >
                <span
                  className={cn(
                    "block text-xs font-medium",
                    active ? "text-foreground" : "text-muted-foreground"
                  )}
                >
                  {option.label}
                </span>
                <span className="block truncate text-[0.68rem] text-muted-foreground/80">
                  {option.hint}
                </span>
              </button>
            );
          })}
        </div>

        {mode === "corpus" ? <CorpusEvalPanel /> : <StandardBenchmarkPanel />}
      </div>
    </div>
  );
}
