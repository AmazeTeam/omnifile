import { useEffect, useRef, useState } from "react";

import { EmptyState } from "@/components/shared/empty-state";
import { AskEntry } from "@/features/ask/components/AskEntry";
import type { AskTurn } from "@/features/ask/state/ask-store";

interface AskTranscriptProps {
  turns: AskTurn[];
  isStreaming: boolean;
}

const NEAR_BOTTOM_PX = 48;
const TOP_FADE_PX = 32;
const BOTTOM_FADE_PX = 40;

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
  const [scrolledDown, setScrolledDown] = useState(false);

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
    // Only fade the top edge once there's actually something above to hint
    // at -- at scrollTop 0 a fade would imply hidden content that isn't there.
    setScrolledDown(el.scrollTop > 8);
  }

  function jumpToLatest() {
    containerRef.current?.scrollTo({ top: containerRef.current.scrollHeight, behavior: "smooth" });
    setUserScrolledUp(false);
  }

  if (turns.length === 0) {
    // No bg-background here (unlike the populated state below): with no
    // chat yet there's nothing dense to protect from the app-wide dot-grid,
    // and an opaque box behind just this centered prompt was blocking the
    // grid from the rest of the empty page too -- it only showed in the
    // sliver below/around this box (in practice the composer's own row),
    // reading as "grid in the lower third" instead of across the whole
    // blank canvas.
    return (
      <div className="flex flex-1 items-center justify-center p-6">
        <EmptyState title="Ask a question about your indexed documents" />
      </div>
    );
  }

  // Bottom edge always fades -- the composer sits directly below this
  // container regardless of scroll position, so that boundary should always
  // read as "the chat continues past here," not just while scrolled. The top
  // edge only joins in once scrolled down (see handleScroll's comment: at
  // scrollTop 0 a top fade would falsely imply hidden content above).
  const maskImage = `linear-gradient(to bottom, ${
    scrolledDown ? `transparent, black ${TOP_FADE_PX}px,` : "black 0%,"
  } black calc(100% - ${BOTTOM_FADE_PX}px), transparent 100%)`;

  return (
    <div className="relative flex-1 overflow-hidden">
      <div
        ref={containerRef}
        onScroll={handleScroll}
        className="h-full overflow-y-auto px-6 py-6"
        style={{ maskImage, WebkitMaskImage: maskImage }}
      >
        {/* bg-background: opaque, matching the page's own resting color
            exactly (not bg-card) -- blocks the app-wide dot-grid from
            showing through the message text without reading as a distinct
            card surface (docs/DESIGN_PRINCIPLES.md, "never behind dense
            content"). Sized to the chat column itself (max-w-5xl), not the
            full workspace width, so the grid still shows in the margins on
            either side -- was previously the full-width parent, blocking it
            everywhere. Internal padding keeps the first/last message off the
            card's own edges instead of sitting flush against them.
            Deliberately wider than the composer below (max-w-3xl) now --
            a narrower input floating within a wider content area, not the
            two matched exactly. */}
        <div className="bg-background mx-auto flex w-full max-w-5xl flex-col space-y-6 rounded-2xl p-6">
          {turns.map((turn) => (
            <AskEntry key={turn.id} turn={turn} />
          ))}
        </div>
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
