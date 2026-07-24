import { useEffect, useRef, useState } from "react";

import { EmptyState } from "@/components/shared/empty-state";
import { AskEntry } from "@/features/ask/components/AskEntry";
import type { AskTurn } from "@/features/ask/state/ask-store";

interface AskTranscriptProps {
  turns: AskTurn[];
  isStreaming: boolean;
}

const NEAR_BOTTOM_PX = 48;

/**
 * Append-only, scrolls independently. Auto-follows the streaming answer
 * until the user scrolls up, at which point it stops and offers "Jump to
 * latest" instead of yanking their scroll position back -- the frozen
 * spec's "Scrolled away mid-stream" state, same spirit as never moving
 * focus automatically.
 */
export function AskTranscript({ turns, isStreaming }: AskTranscriptProps) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [userScrolledUp, setUserScrolledUp] = useState(false);

  // Reset "scrolled away" the moment streaming ends, so the next question
  // starts back in follow mode. Adjusted during render (React's documented
  // pattern for state derived from a prop transition), not in an effect --
  // an effect here would fire an extra render for no external synchronization.
  const [prevIsStreaming, setPrevIsStreaming] = useState(isStreaming);
  if (isStreaming !== prevIsStreaming) {
    setPrevIsStreaming(isStreaming);
    if (!isStreaming) setUserScrolledUp(false);
  }

  useEffect(() => {
    if (isStreaming && !userScrolledUp) {
      containerRef.current?.scrollTo({ top: containerRef.current.scrollHeight });
    }
  }, [turns, isStreaming, userScrolledUp]);

  function handleScroll() {
    const el = containerRef.current;
    if (!el) return;
    const distanceFromBottom = el.scrollHeight - el.scrollTop - el.clientHeight;
    setUserScrolledUp(distanceFromBottom > NEAR_BOTTOM_PX);
  }

  function jumpToLatest() {
    containerRef.current?.scrollTo({ top: containerRef.current.scrollHeight, behavior: "smooth" });
    setUserScrolledUp(false);
  }

  if (turns.length === 0) {
    return (
      <div className="flex flex-1 items-center justify-center p-6">
        <EmptyState title="Ask a question about your indexed documents" />
      </div>
    );
  }

  return (
    <div className="relative flex-1 overflow-hidden">
      <div
        ref={containerRef}
        onScroll={handleScroll}
        className="h-full space-y-6 overflow-y-auto px-6 py-6"
      >
        {turns.map((turn) => (
          <AskEntry key={turn.id} turn={turn} />
        ))}
      </div>
      {userScrolledUp && isStreaming && (
        <button
          type="button"
          onClick={jumpToLatest}
          className="absolute bottom-3 left-1/2 -translate-x-1/2 rounded-full border border-border bg-card px-3.5 py-1 font-mono text-[10.5px] text-primary shadow-sm"
        >
          ↓ Jump to latest
        </button>
      )}
    </div>
  );
}
