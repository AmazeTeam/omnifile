import { UserRoundIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";
import { motion } from "motion/react";

import { iconMark } from "@/assets/branding";
import { fileNameOf, fileTypeOf } from "@/features/search/lib/file-type";
import type { AskTurn } from "@/features/ask/state/ask-store";
import { renderAnswerText } from "@/features/ask/lib/render-answer";
import { Badge } from "@/components/ui/badge";
import { Card } from "@/components/ui/card";
import { DocumentPreviewDialog } from "@/components/shared/document-preview-dialog";
import { Disclosure, DisclosureContent, DisclosureTrigger } from "@/components/ui/disclosure";
import { fadeInUp, staggerContainer } from "@/lib/motion";
import { useSearchSessionStore } from "@/features/search/state/search-store";
import type { Citation } from "@/lib/api/types";

interface AskEntryProps {
  turn: AskTurn;
}

function formatTimestamp(iso: string): string {
  const date = new Date(iso);
  const isToday = date.toDateString() === new Date().toDateString();
  const time = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit" }).format(
    date
  );
  if (isToday) return `Today, ${time}`;
  return `${new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" }).format(date)}, ${time}`;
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
  const timestamp = formatTimestamp(turn.createdAt);
  const [previewed, setPreviewed] = useState<Citation | null>(null);

  function searchInstead() {
    // The one explicit, user-triggered exception to Ask/Search keeping fully
    // independent state (approved UX/IA proposal) -- prefill and auto-run,
    // don't just navigate to an empty search box.
    setSearchQuery(turn.question);
    navigate("/search");
  }

  return (
    <div className="flex flex-col gap-4">
      <Message avatar={<UserAvatar />} name="You" timestamp={timestamp}>
        <p className="text-sm font-medium text-foreground">{turn.question}</p>
      </Message>

      <Message avatar={<AssistantAvatar />} name="OmniFile" timestamp={timestamp}>
        {turn.status === "error" ? (
          <p role="alert" className="text-sm text-destructive">
            {turn.errorMessage ?? "Couldn't generate a response. Try again."}
          </p>
        ) : (
          <Card className="p-5">
            <div
              className="text-sm leading-[1.7] text-foreground"
              style={
                turn.finishReason === "no_context"
                  ? { color: "var(--muted-foreground)" }
                  : undefined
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
                <Disclosure className="mt-4">
                  <DisclosureTrigger className="text-[10.5px] font-semibold tracking-wide text-muted-foreground uppercase">
                    Evidence-based sources ({turn.citations.length})
                  </DisclosureTrigger>
                  <DisclosureContent>
                    {/* Relative to this answer's own top match, not a literal
                        reading of `score` -- with the default hybrid search
                        strategy, score is an RRF fusion score
                        (weight/(k+rank), k=60), so the single best result
                        scores ~0.016, not ~1.0. Showing that directly as
                        "2% match" would read as "barely relevant" for what
                        is actually the strongest citation. Normalizing
                        against the list's own max gives an honest relative
                        signal instead of a misleading absolute one. */}
                    {(() => {
                      const maxScore = Math.max(...turn.citations.map((c) => c.score), 0);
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
                              maxScore > 0 ? Math.round((c.score / maxScore) * 100) : null;
                            return (
                              <motion.div key={c.marker} variants={fadeInUp}>
                                <Card interactive={!!c.path} asChild>
                                  <button
                                    type="button"
                                    onClick={() => c.path && setPreviewed(c)}
                                    title={c.path ?? undefined}
                                    disabled={!c.path}
                                    className="flex w-full items-start gap-2.5 p-3 text-left disabled:cursor-default disabled:opacity-60"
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
  name,
  timestamp,
  children,
}: {
  avatar: ReactNode;
  name: string;
  timestamp: string;
  children: ReactNode;
}) {
  return (
    <div className="flex gap-3">
      {avatar}
      <div className="min-w-0 flex-1">
        <div className="mb-1 flex items-baseline gap-2">
          <span className="text-xs font-semibold text-foreground">{name}</span>
          <span className="text-[11px] text-muted-foreground">{timestamp}</span>
        </div>
        {children}
      </div>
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
