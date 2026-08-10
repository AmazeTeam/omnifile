import type { CSSProperties } from "react";
import { XIcon } from "lucide-react";

import { Card } from "@/components/ui/card";
import { IconButton } from "@/components/shared/icon-button";
import { cn } from "@/lib/utils";

interface SuggestedQueryChipProps {
  /** The query text itself -- what gets submitted/populated on click. */
  query: string;
  /** Short explanation of what the example demonstrates. Omitted for
   * recent-search chips, which have nothing to add beyond the query itself. */
  description?: string;
  onClick: () => void;
  /** Only Search's recent-searches list passes this -- Home's suggested
   * examples aren't a user-owned list, so there's nothing to remove. */
  onRemove?: () => void;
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
 * components/. Built on the shared `Card` primitive (visual-overhaul pass).
 *
 * Without `onRemove`, the whole card is one button (`asChild`), same as
 * always. With it, Card can no longer collapse onto a single native button
 * (that would nest the remove button inside it, invalid HTML) -- it becomes
 * a plain relative container holding the query button plus a small
 * absolutely-positioned remove control that stops its own click from
 * bubbling into the query button underneath it.
 */
export function SuggestedQueryChip({
  query,
  description,
  onClick,
  onRemove,
  className,
  style,
}: SuggestedQueryChipProps) {
  if (!onRemove) {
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

  return (
    <Card interactive className={cn("relative", className)} style={style}>
      <button
        type="button"
        onClick={onClick}
        className="flex w-full flex-col gap-1 p-4 pr-9 text-left"
      >
        <span className="truncate text-sm font-medium text-foreground">"{query}"</span>
        {description && (
          <span className="truncate text-xs text-muted-foreground">{description}</span>
        )}
      </button>
      <IconButton
        label={`Remove "${query}" from recent searches`}
        size="icon-xs"
        className="absolute top-2 right-2"
        onClick={(e) => {
          e.stopPropagation();
          onRemove();
        }}
      >
        <XIcon aria-hidden="true" />
      </IconButton>
    </Card>
  );
}
