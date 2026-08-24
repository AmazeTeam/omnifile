import { useEffect } from "react";
import { toast } from "sonner";

import { apiClient } from "@/lib/api";
import type { ChatMessage } from "@/lib/api/types";

import { useAskSessionStore, type AskTurn } from "@/features/ask/state/ask-store";
import { useChatsStore } from "@/features/ask/state/chats-store";

/** Pairs GET /chats/{id}/messages' flat (user, assistant, user, assistant,
 * ...) list back into one AskTurn per exchange -- append_exchange on the
 * backend always writes them in that order, in one transaction, so this
 * never sees a lone unanswered question.
 *
 * finishReason/warnings/toolActivity aren't persisted (chat_messages has no
 * column for any of them -- see docs/conversations.md's v1-simplifications
 * note), so a reloaded "I don't know" answer renders as a normal answer
 * rather than the muted no_context style, and a reloaded turn that used
 * search shows no "Searching..." row (the answer/citations themselves are
 * unaffected); small, deliberate v1 gaps, not bugs. */
function messagesToTurns(messages: ChatMessage[]): AskTurn[] {
  const turns: AskTurn[] = [];
  for (let i = 0; i + 1 < messages.length; i += 2) {
    const question = messages[i];
    const answer = messages[i + 1];
    if (question.role !== "user" || answer.role !== "assistant") continue;
    turns.push({
      id: crypto.randomUUID(),
      question: question.text,
      status: "done",
      text: answer.text,
      citations: answer.citations,
      warnings: [],
      createdAt: question.createdAt,
      toolActivity: [],
    });
  }
  return turns;
}

/** Owns the chat list: fetch on mount, switch, create, delete. Ask's own
 * transcript state (turns) stays in ask-store -- this hook only decides
 * *which* chat is active and makes sure its turns are hydrated. */
export function useChats() {
  const chats = useChatsStore((s) => s.chats);
  const activeChatId = useChatsStore((s) => s.activeChatId);
  const setChats = useChatsStore((s) => s.setChats);
  const setActiveChatId = useChatsStore((s) => s.setActiveChatId);
  const removeChatLocally = useChatsStore((s) => s.removeChatLocally);
  const setTurns = useAskSessionStore((s) => s.setTurns);

  useEffect(() => {
    let cancelled = false;
    apiClient
      .listChats()
      .then((fetched) => {
        if (!cancelled) setChats(fetched);
      })
      .catch(() => {
        // Silent: an empty tray with a working composer is a fine degraded
        // state, and every other screen already tolerates the backend being
        // briefly unreachable at load without a blocking error.
      });
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  async function selectChat(chatId: string) {
    setActiveChatId(chatId);
    if (useAskSessionStore.getState().turnsByChat[chatId]) return; // already cached
    try {
      const messages = await apiClient.getChatMessages(chatId);
      setTurns(chatId, messagesToTurns(messages));
    } catch (err) {
      toast.error("Couldn't load this chat", {
        description: err instanceof Error ? err.message : String(err),
      });
    }
  }

  function createNewChat() {
    setActiveChatId(null);
  }

  async function deleteChat(chatId: string) {
    try {
      await apiClient.deleteChat(chatId);
      removeChatLocally(chatId);
      if (activeChatId === chatId) setActiveChatId(null);
      return true;
    } catch (err) {
      toast.error("Couldn't delete chat", {
        description: err instanceof Error ? err.message : String(err),
      });
      return false;
    }
  }

  return { chats, activeChatId, selectChat, createNewChat, deleteChat };
}
