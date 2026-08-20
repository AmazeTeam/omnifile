import { AnimatePresence, motion } from "motion/react";
import { UploadIcon } from "lucide-react";

import { DURATION_BASE, EASE_STANDARD, scaleIn } from "@/lib/motion";

interface AskDropOverlayProps {
  active: boolean;
}

/**
 * The full-pane "drop here" state for Ask's attach-files feature, shown for
 * as long as a drag is over the window (see useFileDropZone). Covers the
 * transcript + composer column only, not ChatTray -- matches
 * AskComposerTransitionOverlay's scoping, and keeps the invitation to drop
 * pointed at "this conversation" rather than the whole app chrome.
 *
 * Two motion layers on purpose: the dimmed/blurred backdrop is a plain fade
 * (it's a big area -- scaling it would read as the whole page moving), while
 * the drop-zone card itself uses the shared `scaleIn` variant so it reads as
 * a distinct object arriving, not just the backdrop getting darker. Same
 * calm-motion character as every other overlay in this app (see
 * lib/motion.ts) -- no bounce, no overshoot, just a quick settle.
 */
export function AskDropOverlay({ active }: AskDropOverlayProps) {
  return (
    <AnimatePresence>
      {active && (
        <motion.div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 z-40 flex items-center justify-center bg-background/70 backdrop-blur-xs"
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: DURATION_BASE, ease: EASE_STANDARD }}
        >
          <motion.div
            className="flex flex-col items-center gap-3 rounded-2xl border-2 border-dashed border-accent bg-card/90 px-14 py-10 shadow-[var(--shadow-lg)]"
            variants={scaleIn}
            initial="hidden"
            animate="visible"
            exit="hidden"
          >
            <UploadIcon className="size-7 text-accent" aria-hidden="true" />
            <div className="text-center">
              <p className="text-sm font-semibold text-foreground">Drop to attach</p>
              <p className="mt-0.5 text-xs text-muted-foreground">
                Files and folders will be added to this chat
              </p>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
