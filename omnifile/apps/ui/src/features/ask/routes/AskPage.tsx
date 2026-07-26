import { useState } from "react";

import { AskAboutCard } from "@/features/ask/components/AskAboutCard";
import { AskComposer } from "@/features/ask/components/AskComposer";
import { AskTranscript } from "@/features/ask/components/AskTranscript";
import { useAsk } from "@/features/ask/hooks/use-ask";
import { NoIndexedContentEmptyState } from "@/features/library/components/NoIndexedContentEmptyState";
import { useHasIndexedContent } from "@/features/library/hooks/use-has-indexed-content";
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
  const { hasContent, isLoading: contentLoading } = useHasIndexedContent();

  const backendDown = !health.isLoading && !health.data?.reachable;
  // Only replaces the page before any conversation has started -- once the
  // user has real turns in this session, keep showing them even if
  // hasContent later flips (e.g. a source removed mid-session).
  const nothingIndexedYet = !backendDown && !contentLoading && !hasContent && turns.length === 0;

  function handleSubmit() {
    if (!draft.trim() || backendDown) return;
    setLastQuestion(draft.trim());
    void submit(draft);
    setDraft("");
  }

  function handleRecallLast() {
    if (lastQuestion) setDraft(lastQuestion);
  }

  // ---- Nothing indexed yet: same real check and CTA as Search, not a
  // composer the user can type into for a question nothing can answer.
  if (nothingIndexedYet) {
    return (
      <div className="flex h-full flex-col">
        <div className="flex items-center justify-between border-b border-border/60 px-6 py-3">
          <h1 className="text-sm font-medium text-foreground">Ask</h1>
        </div>
        <div className="flex flex-1 items-center justify-center p-6">
          <NoIndexedContentEmptyState className="max-w-md" />
        </div>
      </div>
    );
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

      <div className="flex min-h-0 flex-1">
        <div className="flex min-w-0 flex-1 flex-col">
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

        {/* Static context, not a features panel -- no "Suggested Questions"
            here, since nothing generates suggestions today. See
            AskAboutCard's own docstring. */}
        <aside className="hidden w-72 shrink-0 overflow-y-auto border-l border-border/60 p-4 lg:block">
          <AskAboutCard />
        </aside>
      </div>
    </div>
  );
}
