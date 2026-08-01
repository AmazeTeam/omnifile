import { ChevronRightIcon } from "lucide-react";
import { Link } from "react-router-dom";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

interface StatCardProps {
  icon: LucideIcon;
  label: string;
  value: string;
  /** A plain caption, e.g. "across 2 libraries" -- no dot, no tone. */
  caption?: string;
  /** A colored-dot status line, e.g. "All up to date" -- same
   * plain-text-plus-dot convention LibrarySourceRow already uses for
   * "● indexing", not a StatusBadge pill (that's reserved for compact
   * inline tags, not a card's own status line). Mutually exclusive with
   * `caption` in practice: a card reports either a fact or a status. */
  status?: string;
  to: string;
  tone?: "neutral" | "success" | "warning" | "danger";
}

const TONE_ICON: Record<NonNullable<StatCardProps["tone"]>, string> = {
  neutral: "bg-muted text-muted-foreground",
  success: "bg-success/10 text-success",
  warning: "bg-warning/10 text-warning",
  danger: "bg-destructive/10 text-destructive",
};

const TONE_DOT: Record<NonNullable<StatCardProps["tone"]>, string> = {
  neutral: "bg-muted-foreground",
  success: "bg-success",
  warning: "bg-warning",
  danger: "bg-destructive",
};

const TONE_TEXT: Record<NonNullable<StatCardProps["tone"]>, string> = {
  neutral: "text-muted-foreground",
  success: "text-success",
  warning: "text-warning",
  danger: "text-destructive",
};

/**
 * Every card on Home links somewhere real -- this is the one shape they all
 * share, styled consistently with Library's row containers (rounded-lg,
 * border-border/60) rather than introducing a new "Card" primitive. Each
 * instance surfaces a value already computed from real state (Library's
 * sources, backend health, Settings) and its `to` is an existing route --
 * nothing here is decorative or a placeholder.
 */
export function StatCard({
  icon: Icon,
  label,
  value,
  caption,
  status,
  to,
  tone = "neutral",
}: StatCardProps) {
  return (
    <Link
      to={to}
      className={cn(
        "flex flex-col gap-3 rounded-xl border border-border/60 bg-card p-4 shadow-sm",
        "transition-colors duration-base ease-standard hover:border-border hover:bg-muted/40"
      )}
    >
      <div className="flex items-center justify-between">
        <span
          className={cn("flex size-9 items-center justify-center rounded-full", TONE_ICON[tone])}
        >
          <Icon className="size-4" aria-hidden="true" />
        </span>
        <ChevronRightIcon className="size-4 text-muted-foreground/50" aria-hidden="true" />
      </div>
      <div>
        <div className="text-lg font-semibold text-foreground">{value}</div>
        <div className="text-xs text-muted-foreground">{label}</div>
      </div>
      {caption && <p className="text-xs text-muted-foreground">{caption}</p>}
      {status && (
        <p className={cn("flex items-center gap-1.5 text-xs", TONE_TEXT[tone])}>
          <span
            className={cn("size-1.5 shrink-0 rounded-full", TONE_DOT[tone])}
            aria-hidden="true"
          />
          {status}
        </p>
      )}
    </Link>
  );
}
