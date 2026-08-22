import { useEffect, useState } from "react";

import { useAttachmentsStore } from "@/features/ask/state/attachments-store";
import { platform } from "@/lib/platform";

/**
 * Drives Ask's drag-and-drop drop zone: tracks whether a drag is currently
 * over the window (for AskDropOverlay) and adds dropped paths as attachments
 * (see useAttachmentsStore). One subscription for the whole page rather than
 * one per component -- AskComposer's Browse button and the chip row read
 * useAttachmentsStore directly and don't need their own drop handling.
 */
export function useFileDropZone() {
  const [isDragOver, setIsDragOver] = useState(false);
  const canDropFiles = platform.getPlatformCapabilities().canDropFiles;

  useEffect(() => {
    if (!canDropFiles) return;
    let cancelled = false;
    let unlisten: (() => void) | null = null;

    void platform
      .onFilesDropped((event) => {
        if (event.type === "enter") {
          setIsDragOver(true);
        } else if (event.type === "leave") {
          setIsDragOver(false);
        } else if (event.type === "drop") {
          setIsDragOver(false);
          if (event.paths?.length) void useAttachmentsStore.getState().addPaths(event.paths);
        }
      })
      .then((fn) => {
        if (cancelled) fn();
        else unlisten = fn;
      });

    return () => {
      cancelled = true;
      unlisten?.();
    };
  }, [canDropFiles]);

  return { isDragOver, canDropFiles };
}
