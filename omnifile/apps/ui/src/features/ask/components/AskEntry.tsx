import { TriangleAlertIcon, UserRoundIcon } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";

import { iconMark } from "@/assets/branding";
import { fileNameOf, fileTypeOf } from "@/features/search/lib/file-type";
import type { AskTurn } from "@/features/ask/state/ask-store";
import { renderAnswerText } from "@/features/ask/lib/render-answer";
import { DocumentPreviewDialog } from "@/components/shared/document-preview-dialog";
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
 * Two message blocks per turn -- question, then answer -- sharing one
 * layout (avatar + name + timestamp + content) so the two sides read as
 * one consistent conversation rather than a differently-styled question
 * heading above notebook prose. No like/dislike, no overflow menu: neither
 * has a backend to act on, and a button that does nothing is worse than no
 * button (see docs/UI_ARCHITECTURE.md's note on the Search Inspector's
 * same constraint).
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
    <div className="flex flex-col gap-5">
      <Message avatar={<UserAvatar />} name="You" timestamp={timestamp}>
        <p className="text-sm font-medium text-foreground">{turn.question}</p>
      </Message>

      <Message avatar={<AssistantAvatar />} name="OmniFile" timestamp={timestamp}>
        {turn.status === "error" ? (
          <p role="alert" className="text-sm text-destructive">
            {turn.errorMessage ?? "Couldn't generate a response. Try again."}
          </p>
        ) : (
          <div
            className="text-sm leading-[1.7] text-foreground"
            style={
              turn.finishReason === "no_context" ? { color: "var(--muted-foreground)" } : undefined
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
              <div className="mt-4">
                <p className="mb-2 text-[10.5px] font-semibold tracking-wide text-muted-foreground uppercase">
                  Sources ({turn.citations.length})
                </p>
                <div className="flex flex-col gap-1.5">
                  {turn.citations.map((c) => {
                    const filename = c.path ? fileNameOf(c.path) : "?";
                    const fileType = c.path ? fileTypeOf(c.path) : null;
                    const location = c.pageNumber
                      ? `Page ${c.pageNumber}`
                      : (c.sectionTitle ?? undefined);
                    return (
                      <button
                        key={c.marker}
                        type="button"
                        onClick={() => c.path && setPreviewed(c)}
                        title={c.path ?? undefined}
                        disabled={!c.path}
                        className="flex items-center gap-2 rounded-md border border-border/60 bg-card px-2.5 py-1.5 text-left transition-colors duration-fast ease-standard hover:border-border hover:bg-muted/50 disabled:cursor-default disabled:opacity-60"
                      >
                        {fileType && (
                          <span
                            className={`flex size-6 shrink-0 items-center justify-center rounded ${fileType.badgeClassName}`}
                          >
                            <fileType.icon className="size-3.5" aria-hidden="true" />
                          </span>
                        )}
                        <span className="min-w-0 flex-1 truncate text-xs font-medium text-foreground">
                          [{c.marker}] {filename}
                        </span>
                        {location && (
                          <span className="shrink-0 text-[11px] text-muted-foreground">
                            {location}
                          </span>
                        )}
                      </button>
                    );
                  })}
                </div>
              </div>
            )}
          </div>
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
