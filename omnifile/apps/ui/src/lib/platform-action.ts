import { toast } from "sonner";

import { NotSupportedError } from "@/lib/platform";

/**
 * Shared by every call site that opens/reveals a file (Search's keyboard
 * Enter, double-click, and inspector actions; Ask's citation preview) so
 * the failure UX -- NotSupportedError vs. a real runtime failure -- can't
 * drift between them. Open/reveal failures are transient and file-scoped:
 * a toast, not a state change. See docs/DESIGN_PRINCIPLES.md.
 */
export async function runPlatformAction(
  action: () => Promise<void>,
  failureVerb: string
): Promise<void> {
  try {
    await action();
  } catch (err) {
    if (err instanceof NotSupportedError) {
      toast.error(`Can't ${failureVerb} here`, { description: err.message });
    } else {
      toast.error(`Couldn't ${failureVerb}`, {
        description: err instanceof Error ? err.message : String(err),
      });
    }
  }
}
