import { toast } from "sonner";

import { platform } from "@/lib/platform";

/**
 * Completion feedback for long-running work (indexing, benchmark runs, batch
 * jobs) -- the tasks a user starts and then walks away from.
 *
 * Two channels, deliberately not redundant:
 *   - An in-app toast ALWAYS fires. It is the guaranteed path (no permission,
 *     works in the browser build) and is the right feedback when the user is
 *     already looking at the app.
 *   - An OS notification fires ONLY when the document is hidden or unfocused.
 *     Firing it while the window is in the foreground would just duplicate the
 *     toast with something noisier and slower to dismiss.
 */
export interface TaskCompletion {
  /** What finished, e.g. "Indexing complete". */
  title: string;
  /** One line of detail, e.g. "nfcorpus · 3,603 documents". */
  body: string;
  success: boolean;
}

/** True when the user is not currently looking at the app window. */
function isBackgrounded(): boolean {
  if (typeof document === "undefined") return false;
  return document.visibilityState === "hidden" || !document.hasFocus();
}

export function notifyTaskComplete({ title, body, success }: TaskCompletion): void {
  if (success) {
    toast.success(title, { description: body });
  } else {
    toast.error(title, { description: body });
  }

  if (isBackgrounded()) {
    // Fire-and-forget: notify() never throws and reports failure by resolving
    // false, so a blocked notification can't disturb the calling task.
    void platform.notify({ title, body });
  }
}
