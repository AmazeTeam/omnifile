import { create } from "zustand";

import type { Citation, FinishReason } from "@/lib/api";

export type AskTurnStatus = "streaming" | "done" | "cancelled" | "error";

export interface AskTurn {
  id: string;
  question: string;
  status: AskTurnStatus;
  /** Accumulates as deltas arrive; final once status is "done". */
  text: string;
  citations: Citation[];
  finishReason?: FinishReason;
  /** Source documents flagged for instruction-like text -- see Answer.warnings. */
  warnings: string[];
  errorMessage?: string;
  /** Set once, at submit time (see useAsk) -- when the question was asked,
   * not persisted server-side (this session's turns aren't either). */
  createdAt: string;
}

interface AskSessionState {
  turns: AskTurn[];
  addTurn: (turn: AskTurn) => void;
  appendDelta: (id: string, text: string) => void;
  finalizeTurn: (id: string, patch: Partial<AskTurn>) => void;
  clear: () => void;
}

/**
 * Zustand, not useState, for the same reason search-store.ts is: navigating
 * away unmounts AskPage, and the transcript must survive that -- "context
 * never disappears" (docs/DESIGN_PRINCIPLES.md). Every turn is independent
 * (no true multi-turn memory -- deferred, see the frozen UX/IA proposal's
 * Conversation model section); this store only makes the *display* durable.
 */
export const useAskSessionStore = create<AskSessionState>((set) => ({
  turns: [],

  addTurn: (turn) => set((s) => ({ turns: [...s.turns, turn] })),

  appendDelta: (id, text) =>
    set((s) => ({
      turns: s.turns.map((t) => (t.id === id ? { ...t, text: t.text + text } : t)),
    })),

  finalizeTurn: (id, patch) =>
    set((s) => ({
      turns: s.turns.map((t) => (t.id === id ? { ...t, ...patch } : t)),
    })),

  clear: () => set({ turns: [] }),
}));
