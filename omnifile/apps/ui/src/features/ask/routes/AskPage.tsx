import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { EraserIcon } from "lucide-react";
import { motion } from "motion/react";

import { IconButton } from "@/components/shared/icon-button";
import { AskComposer } from "@/features/ask/components/AskComposer";
import { AskComposerTransitionOverlay } from "@/features/ask/components/AskComposerTransitionOverlay";
import { AskTranscript } from "@/features/ask/components/AskTranscript";
import { useAsk } from "@/features/ask/hooks/use-ask";
import { useAskTransitionStore } from "@/features/ask/state/ask-transition-store";
import { NoIndexedContentEmptyState } from "@/features/library/components/NoIndexedContentEmptyState";
import { useHasIndexedContent } from "@/features/library/hooks/use-has-indexed-content";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { useSlashFocus } from "@/lib/hooks/use-slash-focus";
import { fadeInUp } from "@/lib/motion";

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
  useSlashFocus("ask-input");

  // Home-to-Ask handoff (see AskComposerTransitionOverlay's docstring for
  // why this is a FLIP overlay, not a true cross-route layoutId). `pending`
  // is only ever set by Home's launch(); a direct visit to /ask never
  // touches any of this.
  const pending = useAskTransitionStore((s) => s.pending);
  const clearTransition = useAskTransitionStore((s) => s.clear);
  const composerWrapperRef = useRef<HTMLDivElement>(null);
  const [transitionTarget, setTransitionTarget] = useState<{
    top: number;
    left: number;
    width: number;
    height: number;
  } | null>(null);

  // Measured before paint (not an effect) so the overlay's first frame
  // already knows where it's animating to -- an effect would paint one
  // frame of the real composer with no overlay covering it first.
  useLayoutEffect(() => {
    if (pending && composerWrapperRef.current) {
      const rect = composerWrapperRef.current.getBoundingClientRect();
      setTransitionTarget({
        top: rect.top,
        left: rect.left,
        width: rect.width,
        height: rect.height,
      });
    }
  }, [pending]);

  // Backstop, not the primary mechanism: requestAnimationFrame (what
  // AskComposerTransitionOverlay's tween runs on) is paused by the browser
  // for a backgrounded/hidden window, which would otherwise leave
  // `onAnimationComplete` never firing and the overlay stuck forever --
  // e.g. a user who alt-tabs away the instant they submit from Home. This
  // clears the transition unconditionally well after the animation's own
  // duration, so the worst case is "no animation played," never "the
  // composer is permanently covered."
  useEffect(() => {
    if (!pending) return;
    const timer = window.setTimeout(clearTransition, 600);
    return () => window.clearTimeout(timer);
  }, [pending, clearTransition]);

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
      <div className="flex h-full flex-col items-center justify-center p-6">
        <NoIndexedContentEmptyState className="max-w-md" />
      </div>
    );
  }

  return (
    <div className="relative flex h-full flex-col">
      {/* Floating, not a full-width bar -- "Ask" repeats what the nav
          already shows (docs/DESIGN_PRINCIPLES.md, "Minimal chrome"), and a
          whole header row existed only to hold this one button. */}
      {turns.length > 0 && (
        <IconButton
          label="Clear conversation"
          size="icon-sm"
          onClick={clear}
          className="absolute top-3 right-4 z-10"
        >
          <EraserIcon aria-hidden="true" />
        </IconButton>
      )}

      <div className="flex min-h-0 flex-1 flex-col">
        {/* Entrance animation only plays for the Home-handoff arrival --
            an ordinary visit to /ask (pending === null) renders instantly,
            same as before. */}
        <motion.div
          className="flex min-h-0 flex-1 flex-col"
          {...(pending
            ? { variants: fadeInUp, initial: "hidden" as const, animate: "visible" as const }
            : {})}
        >
          <AskTranscript turns={turns} isStreaming={isStreaming} />
        </motion.div>

        {backendDown && (
          <div
            role="status"
            className="flex items-center justify-between gap-3 px-6 pt-2 font-mono text-[11.5px] text-destructive"
          >
            <span>Ask is unavailable while OmniFile reconnects.</span>
          </div>
        )}

        {/* Centered, floating, with room to breathe below it -- was a
            full-width bar flush against the window edge. Deliberately
            narrower than the transcript's own max-w-5xl above -- a
            compact input floating within a wider content column, not
            matched to it. */}
        <div className="flex justify-center px-6 pt-2 pb-8">
          <div ref={composerWrapperRef} className="w-full max-w-3xl">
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
        </div>
      </div>

      {pending && transitionTarget && (
        <AskComposerTransitionOverlay
          origin={pending.originRect}
          target={transitionTarget}
          question={pending.question}
          onDone={clearTransition}
        />
      )}
    </div>
  );
}
