import type { CSSProperties } from "react";

import { Card } from "@/components/ui/card";

interface SuggestedQueryChipProps {
  /** The query text itself -- what gets submitted/populated on click. */
  query: string;
  /** Short explanation of what the example demonstrates. Omitted for
   * recent-search chips, which have nothing to add beyond the query itself. */
  description?: string;
  onClick: () => void;
  className?: string;
  /** Still supported for callers not yet migrated to lib/motion.ts's
   * staggerContainer (Search's recent-searches list, deferred to the next
   * checkpoint) -- entrance timing, not layout. */
  style?: CSSProperties;
}

/**
 * A single example/recent query, compact enough for several per row --
 * shared between Home's suggested-search examples and Search's
 * recent-searches list, so it lives here rather than under one feature's
 * components/. Built on the shared `Card` primitive (visual-overhaul pass)
 * via `asChild`, same as QuickActionCard/StatCard.
 */
export function SuggestedQueryChip({
  query,
  description,
  onClick,
  className,
  style,
}: SuggestedQueryChipProps) {
  return (
    <Card interactive asChild className={className} style={style}>
      <button type="button" onClick={onClick} className="flex w-full flex-col gap-1 p-4 text-left">
        <span className="truncate text-sm font-medium text-foreground">"{query}"</span>
        {description && (
          <span className="truncate text-xs text-muted-foreground">{description}</span>
        )}
      </button>
    </Card>
  );
}
