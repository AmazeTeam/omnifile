import { useState } from "react";

import { AskComposer } from "@/features/ask/components/AskComposer";
import { AskTranscript } from "@/features/ask/components/AskTranscript";
import { useAsk } from "@/features/ask/hooks/use-ask";
import { useBackendHealth } from "@/lib/api/use-backend-health";

/**
 * The research-notebook workspace: one continuous solid surface, transcript
 * above a stable composer. Backend-unavailable never replaces transcript
 * history -- it's a compact notice near the composer, which is the one
 * thing that gets disabled. See the frozen visual spec, "Backend
 * unavailable" and DESIGN_PRINCIPLES.md's frost/solid-surface rule.
 */
export function AskPage() {
  const [draft, setDraft] = useState("");
  const [lastQuestion, setLastQuestion] = useState("");
  const health = useBackendHealth();
  const { turns, isStreaming, submit, cancel, clear } = useAsk();

  const backendDown = !health.isLoading && !health.data?.reachable;

  function handleSubmit() {
    if (!draft.trim() || backendDown) return;
    setLastQuestion(draft.trim());
    void submit(draft);
    setDraft("");
  }

  function handleRecallLast() {
    if (lastQuestion) setDraft(lastQuestion);
  }

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-center justify-between border-b border-border/60 px-6 py-3">
        <h1 className="text-sm font-medium text-foreground">Ask</h1>
        {turns.length > 0 && (
          <button
            type="button"
            onClick={clear}
            className="text-xs text-muted-foreground hover:text-foreground"
          >
            Clear
          </button>
        )}
      </div>

      <AskTranscript turns={turns} isStreaming={isStreaming} />

      {backendDown && (
        <div
          role="status"
          className="flex items-center justify-between gap-3 px-6 pt-2 font-mono text-[11.5px] text-destructive"
        >
          <span>Ask is unavailable while OmniFile reconnects.</span>
        </div>
      )}

      <AskComposer
        value={draft}
        onValueChange={setDraft}
        onSubmit={handleSubmit}
        onCancel={cancel}
        onRecallLast={handleRecallLast}
        isStreaming={isStreaming}
        disabled={backendDown}
      />
    </div>
  );
}
