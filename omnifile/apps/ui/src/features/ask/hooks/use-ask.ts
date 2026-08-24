import { useRef } from "react";

import { apiClient } from "@/lib/api";

import { useAskSessionStore } from "@/features/ask/state/ask-store";
import { useAttachmentsStore } from "@/features/ask/state/attachments-store";
import { useChatsStore } from "@/features/ask/state/chats-store";
import { deriveChatTitle } from "@/features/ask/lib/derive-title";

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

/**
 * Owns submit/stream/cancel, scoped to whichever chat is currently active
 * (chats-store.activeChatId). Single-flight per chat, not globally -- the
 * frozen visual spec's reasoning (the backend defines no concurrency
 * semantics across simultaneous calls sharing no session) still applies to
 * one chat, but switching to a different chat and asking something there
 * while the first is still streaming is a real, useful thing multi-chat
 * exists to allow.
 */
export function useAsk() {
  const activeChatId = useChatsStore((s) => s.activeChatId);
  const setActiveChatId = useChatsStore((s) => s.setActiveChatId);
  const addChatLocally = useChatsStore((s) => s.addChatLocally);
  const touchChatLocally = useChatsStore((s) => s.touchChatLocally);

  const turns = useAskSessionStore((s) => (activeChatId ? s.turnsByChat[activeChatId] : undefined)) ?? [];
  const addTurn = useAskSessionStore((s) => s.addTurn);
  const appendDelta = useAskSessionStore((s) => s.appendDelta);
  const addToolCall = useAskSessionStore((s) => s.addToolCall);
  const resolveToolCall = useAskSessionStore((s) => s.resolveToolCall);
  const finalizeTurn = useAskSessionStore((s) => s.finalizeTurn);

  const controllerRef = useRef<AbortController | null>(null);
  const isStreaming = turns.some((t) => t.status === "streaming");

  async function submit(question: string) {
    const trimmed = question.trim();
    if (!trimmed || isStreaming) return;

    // Only fully-resolved attachments with real indexed content contribute
    // to the scope -- a still-resolving or failed/empty chip must never
    // silently narrow (or silently fail to narrow) what gets searched.
    const attachments = useAttachmentsStore.getState().attachments;
    const scopeJobIds = attachments
      .filter((a) => a.status === "resolved" && a.docCount > 0)
      .flatMap((a) => a.jobIds);

    // No active chat yet -- this question starts a brand-new one. Minted
    // client-side (crypto.randomUUID(), same convention turn ids already
    // use) so there's no round-trip before the user can type; the backend
    // creates the matching chat_sessions row the first time /ask persists
    // an exchange under this id.
    let chatId = activeChatId;
    if (!chatId) {
      chatId = crypto.randomUUID();
      const now = new Date().toISOString();
      addChatLocally({ id: chatId, title: deriveChatTitle(trimmed), createdAt: now, updatedAt: now });
      setActiveChatId(chatId);
    }

    const id = crypto.randomUUID();
    addTurn(chatId, {
      id,
      question: trimmed,
      status: "streaming",
      text: "",
      citations: [],
      warnings: [],
      createdAt: new Date().toISOString(),
      toolActivity: [],
    });

    const controller = new AbortController();
    controllerRef.current = controller;

    try {
      const streamed = await apiClient.ask(trimmed, {
        signal: controller.signal,
        chatId,
        scopeJobIds: scopeJobIds.length > 0 ? scopeJobIds : undefined,
      });
      for await (const event of streamed.events) {
        if (event.kind === "delta") {
          appendDelta(chatId, id, event.text);
        } else if (event.kind === "toolCall") {
          addToolCall(chatId, id, {
            callId: event.callId,
            name: event.name,
            status: "running",
            arguments: event.arguments,
          });
        } else {
          resolveToolCall(chatId, id, event.callId, event.summary);
        }
      }
      const answer = await streamed.answer;
      finalizeTurn(chatId, id, {
        status: "done",
        text: answer.text,
        citations: answer.citations,
        finishReason: answer.finishReason,
        warnings: answer.warnings,
      });
      // Re-sorts the tray to the top without waiting for the next GET /chats
      // refetch -- title/createdAt are left untouched (see touchChatLocally).
      touchChatLocally(chatId, new Date().toISOString());
    } catch (err) {
      if (isAbortError(err)) {
        finalizeTurn(chatId, id, { status: "cancelled" });
      } else {
        finalizeTurn(chatId, id, {
          status: "error",
          errorMessage: err instanceof Error ? err.message : "Couldn't generate a response.",
        });
      }
    } finally {
      controllerRef.current = null;
    }
  }

  function cancel() {
    controllerRef.current?.abort();
  }

  return { turns, isStreaming, submit, cancel };
}
