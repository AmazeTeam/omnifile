import { create } from "zustand";

import type { Citation, FinishReason } from "@/lib/api";

export type AskTurnStatus = "streaming" | "done" | "cancelled" | "error";

export type ToolActivityStatus = "running" | "done";

/** One tool call the chat agent made this turn, and (once resolved) its
 * outcome -- see ToolCallEvent/ToolResultEvent in lib/api/types.ts. Rendered
 * by ToolActivityRow, above the answer text, the same way Claude Code shows
 * a tool invocation before its result. */
export interface ToolActivity {
  callId: string;
  name: string;
  status: ToolActivityStatus;
  arguments: Record<string, unknown>;
  /** Set once status is "done" -- short and human-readable (e.g. "Found 3
   * results"), never the raw passage/plan text. */
  summary?: string;
}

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
  /** Set once, at submit time (see useAsk) -- when the question was asked. */
  createdAt: string;
  /** Tool calls this turn made, in the order they started. Empty for a turn
   * that answered directly (no tool was needed) -- the common case. */
  toolActivity: ToolActivity[];
}

interface AskSessionState {
  /** Keyed by chat id -- one chat's turns never leak into another's. A chat
   * not yet fetched from the backend (or never touched this session) simply
   * has no entry; readers treat that the same as an empty array. */
  turnsByChat: Record<string, AskTurn[]>;
  addTurn: (chatId: string, turn: AskTurn) => void;
  appendDelta: (chatId: string, id: string, text: string) => void;
  /** A tool call just started -- appends a "running" entry. */
  addToolCall: (chatId: string, id: string, activity: ToolActivity) => void;
  /** That tool call resolved -- flips its entry to "done" with a summary. */
  resolveToolCall: (chatId: string, id: string, callId: string, summary: string) => void;
  finalizeTurn: (chatId: string, id: string, patch: Partial<AskTurn>) => void;
  /** Replaces a chat's whole turn list -- used to hydrate from
   * GET /chats/{id}/messages when switching to a chat not yet cached here. */
  setTurns: (chatId: string, turns: AskTurn[]) => void;
}

/**
 * Zustand, not useState, for the same reason search-store.ts is: navigating
 * away unmounts AskPage, and the transcript must survive that -- "context
 * never disappears" (docs/DESIGN_PRINCIPLES.md). This store only makes the
 * *display* durable within a session; the database (via chat_store) is the
 * durable record across restarts -- see use-chats.ts's hydration on switch.
 */
export const useAskSessionStore = create<AskSessionState>((set) => ({
  turnsByChat: {},

  addTurn: (chatId, turn) =>
    set((s) => ({
      turnsByChat: { ...s.turnsByChat, [chatId]: [...(s.turnsByChat[chatId] ?? []), turn] },
    })),

  appendDelta: (chatId, id, text) =>
    set((s) => ({
      turnsByChat: {
        ...s.turnsByChat,
        [chatId]: (s.turnsByChat[chatId] ?? []).map((t) =>
          t.id === id ? { ...t, text: t.text + text } : t
        ),
      },
    })),

  addToolCall: (chatId, id, activity) =>
    set((s) => ({
      turnsByChat: {
        ...s.turnsByChat,
        [chatId]: (s.turnsByChat[chatId] ?? []).map((t) =>
          t.id === id ? { ...t, toolActivity: [...t.toolActivity, activity] } : t
        ),
      },
    })),

  resolveToolCall: (chatId, id, callId, summary) =>
    set((s) => ({
      turnsByChat: {
        ...s.turnsByChat,
        [chatId]: (s.turnsByChat[chatId] ?? []).map((t) =>
          t.id === id
            ? {
                ...t,
                toolActivity: t.toolActivity.map((a) =>
                  a.callId === callId ? { ...a, status: "done" as const, summary } : a
                ),
              }
            : t
        ),
      },
    })),

  finalizeTurn: (chatId, id, patch) =>
    set((s) => ({
      turnsByChat: {
        ...s.turnsByChat,
        [chatId]: (s.turnsByChat[chatId] ?? []).map((t) =>
          t.id === id ? { ...t, ...patch } : t
        ),
      },
    })),

  setTurns: (chatId, turns) =>
    set((s) => ({ turnsByChat: { ...s.turnsByChat, [chatId]: turns } })),
}));
