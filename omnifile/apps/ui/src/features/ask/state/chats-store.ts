import { create } from "zustand";
import { persist } from "zustand/middleware";

import type { ChatSummary } from "@/lib/api/types";

interface ChatsState {
  /** Server state (GET /chats), refetched on load -- not itself persisted,
   * so it never drifts from the database. See use-chats.ts. */
  chats: ChatSummary[];
  setChats: (chats: ChatSummary[]) => void;
  /** Inserts one brand-new row -- used for the optimistic "New chat" entry
   * use-ask.ts adds before the first message's response has come back. A
   * no-op if a chat with this id is already present (never overwrites an
   * existing row's title/createdAt). */
  addChatLocally: (chat: ChatSummary) => void;
  /** Bumps updatedAt and re-sorts to the top, without touching title or
   * createdAt -- called after every message so the tray reorders instantly
   * instead of waiting for the next GET /chats refetch. */
  touchChatLocally: (chatId: string, updatedAt: string) => void;
  removeChatLocally: (chatId: string) => void;

  /** null = no chat selected yet / "New chat" pending its first message.
   * Persisted so relaunching the app returns to the same chat. */
  activeChatId: string | null;
  setActiveChatId: (chatId: string | null) => void;
}

export const useChatsStore = create<ChatsState>()(
  persist(
    (set) => ({
      chats: [],
      setChats: (chats) => set({ chats }),
      addChatLocally: (chat) =>
        set((s) => (s.chats.some((c) => c.id === chat.id) ? s : { chats: [chat, ...s.chats] })),
      touchChatLocally: (chatId, updatedAt) =>
        set((s) => {
          const existing = s.chats.find((c) => c.id === chatId);
          if (!existing) return s;
          const rest = s.chats.filter((c) => c.id !== chatId);
          return { chats: [{ ...existing, updatedAt }, ...rest] };
        }),
      removeChatLocally: (chatId) =>
        set((s) => ({ chats: s.chats.filter((c) => c.id !== chatId) })),

      activeChatId: null,
      setActiveChatId: (chatId) => set({ activeChatId: chatId }),
    }),
    {
      name: "omnifile-chats-state",
      partialize: (state) => ({ activeChatId: state.activeChatId }),
    }
  )
);
