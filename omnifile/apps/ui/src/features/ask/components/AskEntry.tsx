import { useNavigate } from "react-router-dom";

import type { AskTurn } from "@/features/ask/state/ask-store";
import { renderAnswerText } from "@/features/ask/lib/render-answer";
import { useSearchSessionStore } from "@/features/search/state/search-store";
import { runPlatformAction } from "@/lib/platform-action";
import { platform } from "@/lib/platform";

interface AskEntryProps {
  turn: AskTurn;
}

/**
 * One notebook entry: a compact muted question heading above full-width
 * answer prose -- never a chat bubble, never a card. See the frozen visual
 * spec's thesis. Citations are plain clickable pills that open the file
 * directly; the richer preview-popover interaction from that spec is
 * explicitly deferred for this slice, not silently dropped.
 */
export function AskEntry({ turn }: AskEntryProps) {
  const navigate = useNavigate();
  const setSearchQuery = useSearchSessionStore((s) => s.setQuery);

  function searchInstead() {
    // The one explicit, user-triggered exception to Ask/Search keeping fully
    // independent state (approved UX/IA proposal) -- prefill and auto-run,
    // don't just navigate to an empty search box.
    setSearchQuery(turn.question);
    navigate("/search");
  }

  return (
    <div className="max-w-[66ch] border-t border-border/60 pt-6 first:border-t-0 first:pt-0">
      <div className="mb-2.5 flex items-baseline gap-2">
        <span className="font-mono text-[10px] tracking-wide text-muted-foreground/70 uppercase">
          Asked
        </span>
        {turn.status === "streaming" && (
          <span className="font-mono text-[10px] tracking-wide text-accent uppercase">
            ● generating
          </span>
        )}
      </div>
      <div className="mb-3.5 text-[13.5px] font-semibold text-muted-foreground">
        {turn.question}
      </div>

      {turn.status === "error" ? (
        <p role="alert" className="font-mono text-xs text-destructive">
          {turn.errorMessage ?? "Couldn't generate a response. Try again."}
        </p>
      ) : (
        <div
          className="text-[14.5px] leading-[1.7] text-foreground"
          style={
            turn.finishReason === "no_context" ? { color: "var(--muted-foreground)" } : undefined
          }
        >
          {renderAnswerText(turn.text)}
          {turn.status === "streaming" && (
            <span
              aria-hidden="true"
              className="ml-0.5 inline-block h-[13px] w-[6px] animate-pulse rounded-[1px] bg-accent align-[-2px]"
            />
          )}

          {turn.status === "cancelled" && (
            <div className="mt-2.5 flex items-center gap-1.5 font-mono text-xs text-muted-foreground">
              <span className="size-[7px] shrink-0 bg-current" aria-hidden="true" />
              Response stopped
            </div>
          )}

          {turn.status === "done" && turn.finishReason === "no_context" && (
            <div>
              <button
                type="button"
                onClick={searchInstead}
                className="mt-2.5 inline-block text-[12.5px] text-primary underline decoration-1 underline-offset-2"
              >
                Search documents →
              </button>
            </div>
          )}

          {turn.status === "done" && turn.citations.length > 0 && (
            <div className="mt-3.5 flex flex-wrap gap-1.5">
              {turn.citations.map((c) => {
                const filename = c.path?.split(/[\\/]/).filter(Boolean).pop() ?? c.path ?? "?";
                const location = c.pageNumber
                  ? `p. ${c.pageNumber}`
                  : (c.sectionTitle ?? undefined);
                return (
                  <button
                    key={c.marker}
                    type="button"
                    onClick={() =>
                      c.path &&
                      void runPlatformAction(
                        () => platform.openFile({ path: c.path! }),
                        "open the file"
                      )
                    }
                    title={c.path ?? undefined}
                    className="max-w-[210px] truncate rounded-full border border-border px-2.5 py-0.5 font-mono text-[10.5px] text-primary hover:bg-primary/10"
                  >
                    [{c.marker}] {filename}
                    {location ? ` · ${location}` : ""}
                  </button>
                );
              })}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
