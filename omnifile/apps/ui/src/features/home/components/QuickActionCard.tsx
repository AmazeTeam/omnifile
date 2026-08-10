import { ChevronRightIcon, type LucideIcon } from "lucide-react";

import { Card } from "@/components/ui/card";

interface QuickActionCardProps {
  icon: LucideIcon;
  title: string;
  description: string;
  onClick: () => void;
}

/**
 * The two entry points the hero's mode toggle doesn't make explicit --
 * clicking either navigates to the real Search/Ask screen (and pre-selects
 * the matching mode on the hero, kept in sync via the same `mode` state).
 * A button, not a Link: it also needs to flip the hero's mode before
 * navigating. Built on the shared `Card` primitive (visual-overhaul pass)
 * via `asChild`, so it gets the same hover lift/glow as every other card.
 */
export function QuickActionCard({ icon: Icon, title, description, onClick }: QuickActionCardProps) {
  return (
    <Card interactive asChild>
      <button
        type="button"
        onClick={onClick}
        className="flex w-full items-center gap-4 p-5 text-left"
      >
        <span className="flex size-11 shrink-0 items-center justify-center rounded-full bg-primary/10 text-primary">
          <Icon className="size-5" aria-hidden="true" />
        </span>
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold text-foreground">{title}</div>
          <p className="truncate text-xs text-muted-foreground">{description}</p>
        </div>
        <ChevronRightIcon className="size-4 shrink-0 text-muted-foreground/50" aria-hidden="true" />
      </button>
    </Card>
  );
}
