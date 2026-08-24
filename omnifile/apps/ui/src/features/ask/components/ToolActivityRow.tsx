import { Loader2Icon } from "lucide-react";
import { motion } from "motion/react";

import { formatToolArguments, toolPresentation, type ToolActivityGroup } from "@/features/ask/lib/format-tool-activity";
import { fadeInUp } from "@/lib/motion";
import { cn } from "@/lib/utils";

interface ToolActivityRowProps {
  group: ToolActivityGroup;
}

/**
 * One tool call -- or, when the model retried the same search and kept
 * finding nothing, one collapsed row for the whole streak (see
 * groupToolActivity) -- shown live the way Claude Code shows tool use
 * inline: an icon + a plain-language verb while it runs ("Searching your
 * documents"), replaced by a short outcome once it resolves ("Found 3
 * results") -- never the raw passage/plan text, which belongs in the answer
 * itself, not here.
 *
 * Deliberately calm: muted surface, no color-only state (a spinner + label
 * pairing carries "running", not a color), and no loud checkmark for "done"
 * -- the tool's own icon simply stops spinning, matching this app's existing
 * "small mark, not a badge" treatment for a finished/stopped state (see
 * AskEntry.tsx's "Response stopped" indicator).
 */
export function ToolActivityRow({ group }: ToolActivityRowProps) {
  const { icon: Icon, runningLabel } = toolPresentation(group.name);
  const isRunning = group.status === "running";
  const argsText = formatToolArguments(group.name, group.arguments);
  const attemptsSuffix = group.attempts > 1 ? ` · ${group.attempts} attempts` : "";

  return (
    <motion.div
      variants={fadeInUp}
      role="status"
      className="flex items-center gap-2 rounded-lg border border-border/60 bg-muted/40 px-2.5 py-1.5 text-xs"
    >
      {isRunning ? (
        <Loader2Icon
          className="size-3.5 shrink-0 animate-spin text-muted-foreground"
          aria-hidden="true"
        />
      ) : (
        <Icon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      )}
      <span className={cn("min-w-0 flex-1 truncate", isRunning ? "text-muted-foreground" : "text-foreground/80")}>
        {isRunning ? (
          <>
            <span className="font-medium text-foreground/80">{runningLabel}</span>
            {argsText && <span className="text-muted-foreground"> · {argsText}</span>}
            {group.attempts > 1 && <span className="text-muted-foreground"> (attempt {group.attempts})</span>}
          </>
        ) : (
          <>
            {group.summary}
            {attemptsSuffix && <span className="text-muted-foreground">{attemptsSuffix}</span>}
          </>
        )}
      </span>
    </motion.div>
  );
}
