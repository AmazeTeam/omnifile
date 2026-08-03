import { useState } from "react";
import {
  BotIcon,
  CheckIcon,
  ChevronLeftIcon,
  ChevronRightIcon,
  SparklesIcon,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import type { JudgingQuery, JudgingResult } from "@/lib/api/real-corpus-eval";
import { platform } from "@/lib/platform";
import { cn } from "@/lib/utils";

type LabelValue = "relevant" | "not_relevant" | "highly_relevant";

const LABELS: { value: LabelValue; short: string; tone: string }[] = [
  { value: "highly_relevant", short: "Highly", tone: "bg-success/15 text-success border-success/40" },
  { value: "relevant", short: "Relevant", tone: "bg-primary/15 text-primary border-primary/40" },
  { value: "not_relevant", short: "Not relevant", tone: "bg-destructive/10 text-destructive border-destructive/40" },
];

/**
 * Step 5: judge retrieved results, one query at a time.
 *
 * The list is the UNION of what every strategy returned, deduplicated -- a
 * chunk found by both dense and hybrid is judged once and counts for both.
 * Results pre-judged from query generation are marked, so you can confirm or
 * correct them rather than starting from nothing.
 */
export function JudgingPanel({
  queries,
  onJudge,
  disabled,
}: {
  queries: JudgingQuery[];
  onJudge: (queryId: string, vectorId: string, label: LabelValue) => void;
  disabled: boolean;
}) {
  const [index, setIndex] = useState(0);

  if (queries.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        Nothing to judge yet — run retrieval first.
      </p>
    );
  }

  const current = queries[Math.min(index, queries.length - 1)];
  const totalJudged = queries.reduce((sum, q) => sum + q.judged, 0);
  const totalResults = queries.reduce((sum, q) => sum + q.total, 0);
  const overallPercent = totalResults ? Math.round((totalJudged / totalResults) * 100) : 0;

  return (
    <div className="flex flex-col gap-3">
      {/* Overall judging progress (G) */}
      <div>
        <div className="mb-1 flex items-center justify-between text-xs">
          <span className="text-muted-foreground">
            Judged{" "}
            <span className="font-mono font-medium text-foreground tabular-nums">
              {totalJudged}/{totalResults}
            </span>{" "}
            results across {queries.length} queries
          </span>
          <span className="font-mono text-muted-foreground tabular-nums">{overallPercent}%</span>
        </div>
        <Progress value={overallPercent} className="h-1.5" />
      </div>

      {/* Query navigator */}
      <div className="flex items-center gap-2 rounded-md border border-border/60 px-3 py-2">
        <Button
          size="icon-sm"
          variant="ghost"
          aria-label="Previous query"
          disabled={index === 0}
          onClick={() => setIndex((i) => Math.max(0, i - 1))}
        >
          <ChevronLeftIcon aria-hidden="true" />
        </Button>
        <div className="min-w-0 flex-1 text-center">
          <p className="truncate text-sm font-medium text-foreground">{current.query.query}</p>
          <p className="text-[0.68rem] text-muted-foreground">
            Query {index + 1} of {queries.length} · {current.judged}/{current.total} judged
          </p>
        </div>
        <Button
          size="icon-sm"
          variant="ghost"
          aria-label="Next query"
          disabled={index >= queries.length - 1}
          onClick={() => setIndex((i) => Math.min(queries.length - 1, i + 1))}
        >
          <ChevronRightIcon aria-hidden="true" />
        </Button>
      </div>

      <ul className="flex flex-col gap-1.5">
        {current.results.map((result) => (
          <ResultRow
            key={result.vector_id}
            result={result}
            disabled={disabled}
            onJudge={(label) => onJudge(current.query.id, result.vector_id, label)}
          />
        ))}
      </ul>
    </div>
  );
}

function ResultRow({
  result,
  onJudge,
  disabled,
}: {
  result: JudgingResult;
  onJudge: (label: LabelValue) => void;
  disabled: boolean;
}) {
  const citation = [
    result.path?.split(/[\\/]/).pop(),
    result.page_number != null ? `p.${result.page_number}` : null,
    result.section_title,
  ]
    .filter(Boolean)
    .join(" · ");

  // null in the browser build (no filesystem to read) -- the caption alone is
  // then all there is, rather than a broken image.
  const thumbnail = result.image_path
    ? platform.getAssetUrl({ path: result.image_path })
    : null;

  return (
    <li className="rounded-md border border-border/60 p-3">
      <div className="mb-1 flex flex-wrap items-center gap-2 text-[0.68rem] text-muted-foreground">
        <span className="font-mono">#{result.best_rank}</span>
        <span>{result.source_kind === "image" ? "🖼 image" : "📄 text"}</span>
        <span className="font-mono">{result.score.toFixed(3)}</span>
        <span className="text-muted-foreground/70">{result.strategies.join(", ")}</span>
        {/* Only a human label is authoritative -- a suggestion says which
            machine produced it and that it still needs confirming. */}
        {result.labelSource === "generated" && (
          <span className="flex items-center gap-1 rounded-full bg-warning/10 px-1.5 py-0.5 text-warning">
            <SparklesIcon className="size-3" aria-hidden="true" />
            from generation — confirm
          </span>
        )}
        {result.labelSource === "auto" && (
          <span className="flex items-center gap-1 rounded-full bg-warning/10 px-1.5 py-0.5 text-warning">
            <BotIcon className="size-3" aria-hidden="true" />
            AI suggestion — confirm
          </span>
        )}
        {result.labelSource === "human" && (
          <span className="flex items-center gap-1 rounded-full bg-success/10 px-1.5 py-0.5 text-success">
            <CheckIcon className="size-3" aria-hidden="true" />
            confirmed
          </span>
        )}
      </div>
      {citation && <p className="mb-1 truncate text-[0.68rem] text-muted-foreground">{citation}</p>}

      <div className="mb-2 flex gap-3">
        {/* An image result is judged on whether the PICTURE answers the query
            -- its VLM caption is the thing being tested, not evidence. So show
            the image itself, with the caption beside it as context. */}
        {thumbnail && (
          <img
            src={thumbnail}
            alt={`Figure ${result.image_index} from ${result.path?.split(/[\\/]/).pop() ?? "the document"}`}
            loading="lazy"
            className="h-24 w-32 shrink-0 rounded border border-border/60 bg-muted object-contain"
          />
        )}
        <p className="line-clamp-4 text-xs leading-relaxed text-foreground/90">{result.text}</p>
      </div>

      <div className="flex flex-wrap gap-1.5">
        {LABELS.map((option) => {
          const active = result.label === option.value;
          return (
            <button
              key={option.value}
              type="button"
              disabled={disabled}
              aria-pressed={active}
              onClick={() => onJudge(option.value)}
              className={cn(
                "rounded-md border px-2 py-1 text-[0.7rem] font-medium transition-colors duration-fast",
                "focus-visible:ring-3 focus-visible:ring-ring/50 focus-visible:outline-none",
                "disabled:pointer-events-none disabled:opacity-50",
                active && result.labelSource === "human"
                  ? option.tone
                  : active
                    ? `${option.tone} border-dashed opacity-80`
                    : "border-border/60 text-muted-foreground hover:bg-muted"
              )}
            >
              {option.short}
            </button>
          );
        })}
      </div>
    </li>
  );
}
