import { memo } from "react";
import { motion } from "motion/react";

import { AskIcon } from "@/app/nav-icons";
import { DURATION_SLOW, EASE_STANDARD } from "@/lib/motion";

interface Rect {
  top: number;
  left: number;
  width: number;
  height: number;
}

interface AskComposerTransitionOverlayProps {
  origin: Rect;
  /** The real composer's own landing spot, measured by AskPage once it has
   * mounted -- this overlay renders directly on top of it and animates
   * from `origin`, so it never needs to know Ask's layout itself. */
  target: Rect;
  question: string;
  onDone: () => void;
}

/**
 * The Home-to-Ask composer handoff: a FLIP transform (see the classic
 * First-Last-Invert-Play technique), not a true cross-route `layoutId`
 * animation. A `layoutId` shared between two components only animates
 * smoothly if both are mounted at once (via `AnimatePresence`); Home fully
 * unmounts before Ask mounts under this router, so there's no overlap for
 * Framer Motion's layout projection to interpolate across. This overlay is
 * a standalone box that starts at Home's captured position/size and
 * animates via transform/opacity (never top/left/width/height -- see
 * docs/DESIGN_PRINCIPLES.md's Motion section) to Ask's real composer
 * position, then fades out to reveal it -- same visual result, without
 * needing Home and Ask to coexist or share a component.
 *
 * `memo`'d deliberately: AskPage re-renders on every streamed answer delta
 * (often 20-30/second) while this animation is mid-flight, and without
 * memoization every one of those re-renders the tween never got the
 * uninterrupted ~260ms it needed to actually reach `onAnimationComplete` --
 * observed directly (console-logged renders firing continuously, the
 * completion callback never once). All props here are already referentially
 * stable across those re-renders (state set once, a Zustand action), so
 * `memo`'s default shallow comparison is enough to stop the churn.
 */
export const AskComposerTransitionOverlay = memo(function AskComposerTransitionOverlay({
  origin,
  target,
  question,
  onDone,
}: AskComposerTransitionOverlayProps) {
  const originCenterX = origin.left + origin.width / 2;
  const originCenterY = origin.top + origin.height / 2;
  const targetCenterX = target.left + target.width / 2;
  const targetCenterY = target.top + target.height / 2;

  return (
    <motion.div
      aria-hidden="true"
      className="pointer-events-none fixed z-50 flex items-center gap-2 rounded-2xl border border-border bg-card px-4 shadow-[var(--shadow-md)]"
      style={{
        top: target.top,
        left: target.left,
        width: target.width,
        height: target.height,
      }}
      initial={{
        x: originCenterX - targetCenterX,
        y: originCenterY - targetCenterY,
        scaleX: origin.width / target.width,
        scaleY: origin.height / target.height,
      }}
      animate={{ x: 0, y: 0, scaleX: 1, scaleY: 1 }}
      transition={{ duration: DURATION_SLOW, ease: EASE_STANDARD }}
      onAnimationComplete={onDone}
    >
      <AskIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
      <span className="truncate text-sm text-foreground">{question}</span>
    </motion.div>
  );
});
