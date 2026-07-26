import { Link } from "react-router-dom";
import type { LucideIcon } from "lucide-react";

import { cn } from "@/lib/utils";

interface StatCardProps {
  icon: LucideIcon;
  label: string;
  value: string;
  detail?: string;
  to: string;
  tone?: "neutral" | "success" | "warning" | "danger";
}

const TONE_ICON: Record<NonNullable<StatCardProps["tone"]>, string> = {
  neutral: "bg-muted text-muted-foreground",
  success: "bg-success/10 text-success",
  warning: "bg-warning/10 text-warning",
  danger: "bg-destructive/10 text-destructive",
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
  detail,
  to,
  tone = "neutral",
}: StatCardProps) {
  return (
    <Link
      to={to}
      className={cn(
        "flex flex-col gap-3 rounded-lg border border-border/60 bg-card p-4",
        "transition-colors duration-base ease-standard hover:border-border hover:bg-muted/40"
      )}
    >
      <div className="flex items-center justify-between">
        <span className={cn("flex size-8 items-center justify-center rounded-md", TONE_ICON[tone])}>
          <Icon className="size-4" aria-hidden="true" />
        </span>
      </div>
      <div>
        <div className="text-xl font-semibold text-foreground">{value}</div>
        <div className="text-xs text-muted-foreground">{label}</div>
      </div>
      {detail && <p className="text-xs text-muted-foreground">{detail}</p>}
    </Link>
  );
}
