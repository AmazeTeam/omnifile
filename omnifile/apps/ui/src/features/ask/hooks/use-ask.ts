import { useRef } from "react";

import { apiClient } from "@/lib/api";

import { useAskSessionStore } from "@/features/ask/state/ask-store";

function isAbortError(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

/**
 * Owns submit/stream/cancel. Single-flight by design -- the frozen visual
 * spec disables the composer to new submissions while one turn streams,
 * because the backend defines no concurrency semantics across simultaneous
 * calls sharing no session (see the approved UX/IA proposal's Interaction
 * model). `isStreaming` is exactly what gates that in AskPage.
 */
export function useAsk() {
  const turns = useAskSessionStore((s) => s.turns);
  const addTurn = useAskSessionStore((s) => s.addTurn);
  const appendDelta = useAskSessionStore((s) => s.appendDelta);
  const finalizeTurn = useAskSessionStore((s) => s.finalizeTurn);
  const clear = useAskSessionStore((s) => s.clear);

  const controllerRef = useRef<AbortController | null>(null);
  const isStreaming = turns.some((t) => t.status === "streaming");

  async function submit(question: string) {
    const trimmed = question.trim();
    if (!trimmed || isStreaming) return;

    const id = crypto.randomUUID();
    addTurn({
      id,
      question: trimmed,
      status: "streaming",
      text: "",
      citations: [],
      warnings: [],
      createdAt: new Date().toISOString(),
    });

    const controller = new AbortController();
    controllerRef.current = controller;

    try {
      const streamed = await apiClient.ask(trimmed, { signal: controller.signal });
      for await (const delta of streamed.deltas) {
        appendDelta(id, delta.text);
      }
      const answer = await streamed.answer;
      finalizeTurn(id, {
        status: "done",
        text: answer.text,
        citations: answer.citations,
        finishReason: answer.finishReason,
        warnings: answer.warnings,
      });
    } catch (err) {
      if (isAbortError(err)) {
        finalizeTurn(id, { status: "cancelled" });
      } else {
        finalizeTurn(id, {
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

  return { turns, isStreaming, submit, cancel, clear };
}
