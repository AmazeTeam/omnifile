import { useEffect } from "react";

/**
 * Pressing "/" focuses the given input, on any screen with a primary text
 * field worth jumping to (Home's launcher, Search's bar, Ask's composer) --
 * a Raycast/Spotlight-style convention, not something invented per-screen.
 *
 * Two guards keep it from hijacking a literal "/" keystroke:
 * - Already focused on the target: do nothing, let it type normally.
 * - Focused on *some other* editable element (a different input/textarea/
 *   contenteditable) or inside an open dialog: also do nothing -- "/" must
 *   never steal focus away from text the user is actively typing elsewhere,
 *   or away from a modal's own focus trap.
 */
export function useSlashFocus(inputId: string) {
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "/") return;

      const active = document.activeElement;
      if (active?.id === inputId) return;
      if (active?.closest('[role="dialog"]')) return;
      const isEditable =
        active instanceof HTMLElement &&
        (active.tagName === "INPUT" || active.tagName === "TEXTAREA" || active.isContentEditable);
      if (isEditable) return;

      event.preventDefault();
      document.getElementById(inputId)?.focus();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [inputId]);
}
