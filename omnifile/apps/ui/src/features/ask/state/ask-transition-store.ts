import { create } from "zustand";

interface PendingAskTransition {
  /** Home's composer box, captured the instant it's submitted -- before
   * Home unmounts, so there's no DOM element left to measure once AskPage
   * mounts. Plain numbers (not a live DOMRect), since only the numbers
   * need to survive the navigation. */
  originRect: { top: number; left: number; width: number; height: number };
  question: string;
}

interface AskTransitionState {
  pending: PendingAskTransition | null;
  start: (transition: PendingAskTransition) => void;
  clear: () => void;
}

/**
 * Bridges Home's composer and Ask's composer across a route change for the
 * "box glides down, chat appears in the cleared space" handoff animation.
 * Zustand rather than router `state`, matching how search-store.ts/
 * ask-store.ts already carry session state across navigation in this app --
 * same pattern, not a one-off mechanism.
 *
 * Deliberately only the animation's *origin*, not a full transition engine:
 * AskPage measures its own composer's landing rect itself (it's already
 * mounted there), so this store only needs to carry the one thing that
 * can't be recovered after Home is gone.
 */
export const useAskTransitionStore = create<AskTransitionState>((set) => ({
  pending: null,
  start: (transition) => set({ pending: transition }),
  clear: () => set({ pending: null }),
}));
