import { MinusIcon, PlusIcon, RotateCcwIcon } from "lucide-react";

import { IconButton } from "@/components/shared/icon-button";
import { Button } from "@/components/ui/button";
import { DEFAULT_ZOOM, ZOOM_LEVELS, useUIStore } from "@/state/ui-store";

/**
 * Interface scale control. A stepper rather than a slider: zoom is a discrete
 * ladder (see ZOOM_LEVELS), and the two buttons mirror exactly what
 * Ctrl +/- do, so the shortcut and the control can't disagree.
 */
export function ZoomControl() {
  const zoom = useUIStore((s) => s.zoom);
  const zoomIn = useUIStore((s) => s.zoomIn);
  const zoomOut = useUIStore((s) => s.zoomOut);
  const resetZoom = useUIStore((s) => s.resetZoom);

  const atMin = zoom <= ZOOM_LEVELS[0];
  const atMax = zoom >= ZOOM_LEVELS[ZOOM_LEVELS.length - 1];

  return (
    <div className="flex items-center gap-2">
      <div className="flex items-center gap-1 rounded-lg border border-border/60 p-0.5">
        <IconButton label="Zoom out" size="icon-sm" onClick={zoomOut} disabled={atMin}>
          <MinusIcon aria-hidden="true" />
        </IconButton>
        {/* aria-live: the percentage is the only feedback that the shortcut
            worked, so a screen reader should hear it change. */}
        <span
          aria-live="polite"
          className="min-w-12 text-center font-mono text-xs tabular-nums text-foreground"
        >
          {Math.round(zoom * 100)}%
        </span>
        <IconButton label="Zoom in" size="icon-sm" onClick={zoomIn} disabled={atMax}>
          <PlusIcon aria-hidden="true" />
        </IconButton>
      </div>

      {zoom !== DEFAULT_ZOOM && (
        <Button size="sm" variant="ghost" onClick={resetZoom}>
          <RotateCcwIcon aria-hidden="true" />
          Reset
        </Button>
      )}
    </div>
  );
}
