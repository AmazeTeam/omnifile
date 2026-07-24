import * as React from "react";

import { cn } from "@/lib/utils";

const TONE_DOT: Record<StatusTone, string> = {
  neutral: "bg-muted-foreground",
  brand: "bg-primary",
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-destructive",
};

const TONE_SURFACE: Record<StatusTone, string> = {
  neutral: "bg-muted text-muted-foreground",
  brand: "bg-primary/10 text-primary",
  success: "bg-success/10 text-success",
  warning: "bg-warning/10 text-warning",
  danger: "bg-destructive/10 text-destructive",
};

export type StatusTone = "neutral" | "brand" | "success" | "warning" | "danger";

interface StatusBadgeProps extends React.ComponentProps<"span"> {
  tone?: StatusTone;
  /** Pulses the dot -- reserve for genuinely live/in-progress states. */
  pulse?: boolean;
}

/**
 * A dot + label status indicator, separate from shadcn's Badge: this one is
 * specifically for system/job state (indexed, indexing, failed, offline),
 * not generic tagging. Tone is semantic and independent of the brand accent.
 */
export function StatusBadge({
  tone = "neutral",
  pulse = false,
  className,
  children,
  ...props
}: StatusBadgeProps) {
  return (
    <span
      data-slot="status-badge"
      data-tone={tone}
      className={cn(
        "inline-flex h-5 items-center gap-1.5 rounded-full px-2 text-xs font-medium",
        TONE_SURFACE[tone],
        className
      )}
      {...props}
    >
      <span className="relative flex size-1.5">
        {pulse && (
          <span
            className={cn(
              "absolute inline-flex size-full animate-ping rounded-full opacity-75",
              TONE_DOT[tone]
            )}
            aria-hidden="true"
          />
        )}
        <span className={cn("relative inline-flex size-1.5 rounded-full", TONE_DOT[tone])} />
      </span>
      {children}
    </span>
  );
}
