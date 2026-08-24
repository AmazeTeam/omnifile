import { TriangleAlertIcon, UserRoundIcon } from "lucide-react";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { motion } from "motion/react";

import { iconMark } from "@/assets/branding";
import { fileNameOf, fileTypeOf } from "@/features/search/lib/file-type";
import type { AskTurn } from "@/features/ask/state/ask-store";
import { renderAnswerText } from "@/features/ask/lib/render-answer";
import { groupToolActivity } from "@/features/ask/lib/format-tool-activity";
import { ToolActivityRow } from "@/features/ask/components/ToolActivityRow";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { DocumentPreviewDialog } from "@/components/shared/document-preview-dialog";
import { Disclosure, DisclosureContent, DisclosureTrigger } from "@/components/ui/disclosure";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { fadeInUp, staggerContainer } from "@/lib/motion";
import { cn, formatRelativeTime } from "@/lib/utils";
import { useSearchSessionStore } from "@/features/search/state/search-store";
import { isRefusal, type Citation } from "@/lib/api/types";

interface AskEntryProps {
  turn: AskTurn;
}

/**
 * Question stays plain text (quiet, secondary); the answer becomes its own
 * content block -- a Card, not the identical plain-prose treatment the
 * question gets. This is a deliberate reversal of the pre-overhaul choice
 * to style both sides identically "so they read as one conversation": the
 * brief explicitly asked for the AI answer to read as "a beautiful content
 * block" in the Perplexity mold, where the answer is visually the star and
 * the question is just context above it. No like/dislike, no overflow
 * menu: neither has a backend to act on, and a button that does nothing is
 * worse than no button (see docs/UI_ARCHITECTURE.md's note on the Search
 * Inspector's same constraint).
 */
export function AskEntry({ turn }: AskEntryProps) {
  const navigate = useNavigate();
  const setSearchQuery = useSearchSessionStore((s) => s.setQuery);
  // Recomputed at render time rather than cached -- fine since it's only
  // ever seen on hover (Message hides it otherwise), so it's always fresh
  // exactly when it matters instead of needing a ticking interval to stay
  // accurate while invisible.
  const timestamp = formatRelativeTime(turn.createdAt) ?? "";
  const [previewed, setPreviewed] = useState<Citation | null>(null);
  const [resourcesOpen, setResourcesOpen] = useState(false);
  const [highlightedMarker, setHighlightedMarker] = useState<string | null>(null);
  const entryRef = useRef<HTMLDivElement>(null);

  function searchInstead() {
    // The one explicit, user-triggered exception to Ask/Search keeping fully
    // independent state (approved UX/IA proposal) -- prefill and auto-run,
    // don't just navigate to an empty search box.
    setSearchQuery(turn.question);
    navigate("/search");
  }

  // Clicking a [n] marker in the answer text opens Resources and briefly
  // highlights the matching card. This handler only sets state -- it never
  // touches entryRef itself, so it stays a plain closure that's safe to hand
  // to renderAnswerText() during render (refs may only be read in effects/
  // event handlers, not from a function that itself gets passed around
  // during render -- see the effect below for the actual ref access). The
  // disclosure has to be *controlled* (open/onOpenChange below) for this to
  // be able to force it open; the trigger's own click still toggles it
  // normally either way.
  function handleCitationClick(marker: string) {
    setResourcesOpen(true);
    setHighlightedMarker(marker);
  }

  // Scroll-into-view + the highlight's auto-clear both live here, keyed off
  // highlightedMarker, rather than inline in the click handler -- this is
  // the one place that's unambiguously an effect, not render.
  useEffect(() => {
    if (!highlightedMarker) return;
    // rAF: runs after the disclosure's open animation has had a frame to
    // start -- scrollIntoView on a still-collapsed (height: 0) element has
    // nothing to scroll to yet.
    const frame = requestAnimationFrame(() => {
      entryRef.current
        ?.querySelector(`[data-citation-marker="${highlightedMarker}"]`)
        ?.scrollIntoView({ behavior: "smooth", block: "nearest" });
    });
    const timer = window.setTimeout(() => setHighlightedMarker(null), 1200);
    return () => {
      cancelAnimationFrame(frame);
      window.clearTimeout(timer);
    };
  }, [highlightedMarker]);

  return (
    <div ref={entryRef} className="flex flex-col gap-4">
      <Message avatar={<UserAvatar />} timestamp={timestamp} align="right">
        {/* w-fit: shrinks to the question's own text instead of always
            claiming the full 80% cap -- a two-word question no longer
            renders as a wide, mostly-empty box. max-w-[80%] still caps how
            wide it can grow for a long one. */}
        <div className="ml-auto w-fit max-w-[80%] rounded-2xl bg-muted px-4 py-2.5">
          <p className="text-sm font-medium text-foreground">{turn.question}</p>
        </div>
      </Message>

      <Message avatar={<AssistantAvatar />} timestamp={timestamp}>
        {turn.status === "error" ? (
          <p role="alert" className="text-sm text-destructive">
            {turn.errorMessage ?? "Couldn't generate a response. Try again."}
          </p>
        ) : (
          // w-fit/max-w-[80%], same reasoning as the question bubble above --
          // a short answer no longer stretches the full column width. Long
          // answers still wrap and end up effectively full-width on their
          // own, same as before.
          <Card className="w-fit max-w-[80%] p-5">
            <div
              className="text-sm leading-[1.7] text-foreground"
              style={
                isRefusal(turn.finishReason) ? { color: "var(--muted-foreground)" } : undefined
              }
            >
              {turn.status === "done" && turn.warnings.length > 0 && (
                <div
                  role="status"
                  className="mb-3 flex flex-col gap-1 rounded-md bg-warning/10 px-3 py-2 text-xs text-warning"
                >
                  {turn.warnings.map((warning, i) => (
                    <div key={i} className="flex items-start gap-1.5">
                      <TriangleAlertIcon className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      <span>{warning}</span>
                    </div>
                  ))}
                </div>
              )}

              {turn.toolActivity.length > 0 && (
                <motion.div
                  className="mb-3 flex flex-col gap-1.5"
                  variants={staggerContainer}
                  initial="hidden"
                  animate="visible"
                >
                  {groupToolActivity(turn.toolActivity).map((group) => (
                    <ToolActivityRow key={group.key} group={group} />
                  ))}
                </motion.div>
              )}

              {renderAnswerText(turn.text, handleCitationClick)}

              {turn.status === "cancelled" && (
                <div className="mt-2.5 flex items-center gap-1.5 font-mono text-xs text-muted-foreground">
                  <span className="size-[7px] shrink-0 bg-current" aria-hidden="true" />
                  Response stopped
                </div>
              )}

              {turn.status === "done" && isRefusal(turn.finishReason) && (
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
                <Disclosure className="mt-4" open={resourcesOpen} onOpenChange={setResourcesOpen}>
                  <DisclosureTrigger className="text-[10.5px] font-semibold tracking-wide text-muted-foreground uppercase">
                    Resources ({turn.citations.length})
                  </DisclosureTrigger>
                  {/* DisclosureContent needs overflow-hidden for the Radix
                      collapse/expand height animation, but that also clips
                      anything that renders past its own box once open -- the
                      citation cards' hover-lift shadow, sitting flush against
                      that edge, was getting cut off (worst on the right-hand
                      card in the 2-col grid, whose shadow bleeds furthest
                      into the clipped margin). px-1 gives the shadow room
                      inside the clip boundary; -mx-1 cancels the resulting
                      horizontal shift so the grid still lines up flush with
                      the trigger label above. (Not pb-1/pt-1: Radix measures
                      this element's own height for the open/close animation,
                      and vertical padding added here isn't reliably folded
                      into that measurement -- content can end up taller than
                      the height Radix animates to and get clipped again.) */}
                  <DisclosureContent className="-mx-1 px-1">
                    {/* `relevance` is the cross-encoder's own judgement of this
                        passage against this question, squashed to 0..1 -- an
                        absolute figure, so it can be shown as a percentage.
                        The previous badge normalised `score` against the
                        result set's own maximum, which made the top hit read
                        "100%" by definition: an unrelated PDF showed 100%
                        while the document that actually answered the question
                        showed 53%. Null (no reranker configured) shows no
                        badge at all rather than a number nothing measured. */}
                    {(() => {
                      return (
                        <motion.div
                          className="mt-3 grid grid-cols-1 gap-2 sm:grid-cols-2"
                          variants={staggerContainer}
                          initial="hidden"
                          animate="visible"
                        >
                          {turn.citations.map((c) => {
                            const filename = c.path ? fileNameOf(c.path) : "?";
                            const fileType = c.path ? fileTypeOf(c.path) : null;
                            const location = c.pageNumber
                              ? `Page ${c.pageNumber}`
                              : (c.sectionTitle ?? undefined);
                            const matchPercent =
                              c.relevance != null ? Math.round(c.relevance * 100) : null;
                            return (
                              <motion.div key={c.marker} variants={fadeInUp}>
                                <Card interactive={!!c.path} asChild>
                                  <button
                                    type="button"
                                    data-citation-marker={c.marker}
                                    onClick={() => c.path && setPreviewed(c)}
                                    title={c.path ?? undefined}
                                    disabled={!c.path}
                                    className={cn(
                                      "flex w-full items-start gap-2.5 p-3 text-left transition-colors duration-slow ease-standard disabled:cursor-default disabled:opacity-60",
                                      highlightedMarker === c.marker && "bg-primary/10 ring-2 ring-primary"
                                    )}
                                  >
                                    {fileType && (
                                      <span
                                        className={`flex size-8 shrink-0 items-center justify-center rounded-md ${fileType.badgeClassName}`}
                                      >
                                        <fileType.icon className="size-4" aria-hidden="true" />
                                      </span>
                                    )}
                                    <div className="min-w-0 flex-1">
                                      <div className="flex items-center gap-1.5">
                                        <span className="min-w-0 flex-1 truncate text-xs font-semibold text-foreground">
                                          [{c.marker}] {filename}
                                        </span>
                                        {matchPercent !== null && (
                                          <Badge variant="secondary" className="shrink-0">
                                            {matchPercent}%
                                          </Badge>
                                        )}
                                      </div>
                                      {location && (
                                        <span className="text-[11px] text-muted-foreground">
                                          {location}
                                        </span>
                                      )}
                                    </div>
                                  </button>
                                </Card>
                              </motion.div>
                            );
                          })}
                        </motion.div>
                      );
                    })()}
                  </DisclosureContent>
                </Disclosure>
              )}
            </div>
          </Card>
        )}
      </Message>

      <DocumentPreviewDialog
        key={previewed ? `${turn.id}-${previewed.marker}` : "none"}
        target={
          previewed?.path
            ? {
                path: previewed.path,
                pageNumber: previewed.pageNumber,
                jobId: previewed.jobId,
              }
            : null
        }
        onOpenChange={(open) => !open && setPreviewed(null)}
      />
    </div>
  );
}

function Message({
  avatar,
  timestamp,
  align = "left",
  children,
}: {
  avatar: ReactNode;
  timestamp: string;
  /** Right-aligns the user's own turns (avatar and content mirrored) so the
   * transcript reads left/right like a normal chat thread instead of every
   * message stacking on the same side. */
  align?: "left" | "right";
  children: ReactNode;
}) {
  const isRight = align === "right";
  return (
    <div className={cn("flex items-start gap-3", isRight && "flex-row-reverse")}>
      {/* No more "You"/"OmniFile" label row above the box -- the avatar sits
          directly beside it now. The timestamp still exists, just moved to
          a hover tooltip on the avatar instead of a name row with nothing
          left in it to anchor to. */}
      <Tooltip>
        <TooltipTrigger asChild>{avatar}</TooltipTrigger>
        <TooltipContent side={isRight ? "left" : "right"}>{timestamp}</TooltipContent>
      </Tooltip>
      <div className="min-w-0 flex-1">{children}</div>
    </div>
  );
}

function UserAvatar() {
  return (
    <span className="flex size-8 shrink-0 items-center justify-center rounded-full bg-muted text-muted-foreground">
      <UserRoundIcon className="size-4" aria-hidden="true" />
    </span>
  );
}

function AssistantAvatar() {
  return <img src={iconMark} alt="" aria-hidden="true" className="size-8 shrink-0 rounded-full" />;
}
