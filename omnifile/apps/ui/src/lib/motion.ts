import type { Transition, Variants } from "motion/react";

/**
 * Shared motion primitives for the visual-overhaul pass (see
 * docs/DESIGN_PRINCIPLES.md, "Motion"). One place so every screen reaches
 * for the same easing/duration/stagger instead of inventing motion
 * per-component -- the same reasoning that produced the shared `Disclosure`
 * primitive.
 *
 * Easing/durations are the JS-array translation of index.css's
 * --ease-standard/--ease-emphasized and --duration-fast/base/slow tokens,
 * kept in sync by hand (CSS custom properties can't be read into a JS
 * cubic-bezier array without a runtime getComputedStyle call, which isn't
 * worth it for four constants). If those CSS tokens change, update here too.
 *
 * No spring, no bounce -- carried forward from the pre-overhaul "calm
 * motion" rule. The *amount* of motion increased in this pass; the
 * character (crisp, decelerating, never overshooting) deliberately did not.
 */

export const EASE_STANDARD = [0.2, 0, 0, 1] as const;
export const EASE_EMPHASIZED = [0.3, 0, 0.1, 1] as const;

export const DURATION_FAST = 0.1;
export const DURATION_BASE = 0.16;
export const DURATION_SLOW = 0.26;

/** Matches the "List item stagger" row in DESIGN_PRINCIPLES.md's motion
 * timing table -- 40ms/item. */
export const STAGGER_INTERVAL = 0.04;

const standardTransition: Transition = {
  duration: DURATION_BASE,
  ease: EASE_STANDARD,
};

/** Fade + rise -- replaces the `animate-in fade-in-0 slide-in-from-bottom-1`
 * tw-animate-css pattern used for chips/cards before this pass. Use as a
 * child of `staggerContainer` for a list, or standalone with `initial`/
 * `animate` for a single element (e.g. Home's hero). */
export const fadeInUp: Variants = {
  hidden: { opacity: 0, y: 8 },
  visible: { opacity: 1, y: 0, transition: standardTransition },
};

/** Wrap a list of `fadeInUp` (or similar) children in a `motion.div` with
 * `variants={staggerContainer}` `initial="hidden"` `animate="visible"` --
 * each child staggers in at STAGGER_INTERVAL rather than each one carrying
 * its own manual `animationDelay`. */
export const staggerContainer: Variants = {
  hidden: {},
  visible: {
    transition: { staggerChildren: STAGGER_INTERVAL },
  },
};

/** Small scale-in, for popovers/dialogs if a screen later moves off Radix's
 * own state-driven CSS transitions onto motion. Not used by anything in
 * this pass -- Radix primitives keep their existing transitions. */
export const scaleIn: Variants = {
  hidden: { opacity: 0, scale: 0.97 },
  visible: { opacity: 1, scale: 1, transition: standardTransition },
};

/** Card hover: a subtle lift plus the shadow/glow pairing defined in
 * index.css (--shadow-xl, --shadow-glow) -- applied via className on the
 * card itself (Tailwind box-shadow utilities), this variant only owns the
 * transform. See components/ui/card.tsx. */
export const cardHover: Variants = {
  rest: { y: 0 },
  hover: { y: -2, transition: { duration: DURATION_FAST, ease: EASE_STANDARD } },
};
