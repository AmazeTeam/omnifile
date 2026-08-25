import { useState } from "react";
import {
  ChevronDownIcon,
  ImageOffIcon,
  Loader2Icon,
  PlayIcon,
  RefreshCwIcon,
  XIcon,
} from "lucide-react";

import { Button } from "@/components/ui/button";
import { IconButton } from "@/components/shared/icon-button";
import { StatusBadge } from "@/components/shared/status-badge";
import type { LibrarySource } from "@/lib/api";
import { formatDuration } from "@/lib/format";
import { cn, formatRelativeTime } from "@/lib/utils";

interface LibrarySourceRowProps {
  source: LibrarySource;
  onSync: () => void;
  onRemoveRequest: () => void;
  /** True while this row's removal is in flight -- actions stay disabled so
   * a slow cancel-and-remove can't be triggered twice. */
  busy?: boolean;
}

function fileNameOf(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path;
}

/**
 * Turn a raw vision-model error into something a user can act on.
 *
 * The provider returns a JSON blob naming an internal organization id and a
 * billing upgrade link -- accurate, but it answers "what does the API think"
 * rather than "what do I do". Rate limits dominate in practice and have a real
 * answer (re-sync later), so they are worth naming; anything unrecognised
 * falls through unchanged rather than being flattened into a vague apology.
 */
function humanizeImageError(raw?: string): string | undefined {
  if (!raw) return undefined;
  if (raw.includes("rate_limit_exceeded") || raw.includes("429")) {
    return "Vision model rate limit reached — re-sync later to index these images.";
  }
  if (raw.includes("413") || raw.includes("too large")) {
    return "Image too large for the vision model.";
  }
  return raw;
}

/**
 * One row, not a card -- the list itself is the one workspace container
 * (docs/DESIGN_PRINCIPLES.md). "Up to date" is plain text, not a permanent
 * success badge: only failed/indexing/queued are actionable enough to
 * deserve color, matching the same reasoning already applied to the nav
 * rail's health indicator.
 *
 * Layout: `flex-wrap` on the outer row, not a fixed 3-column split. The
 * name is the only thing with room to claim (`min-w-0 flex-1 basis-40`);
 * the metadata + actions group wraps to its own line under the name
 * instead of squeezing it -- at narrow widths the name never loses to
 * secondary information again (see the Library review's measured
 * 498px-width finding: name rendered at ~6px before this fix).
 */
export function LibrarySourceRow({
  source,
  onSync,
  onRemoveRequest,
  busy = false,
}: LibrarySourceRowProps) {
  const synced = formatRelativeTime(source.lastIndexedAt);
  const [failuresOpen, setFailuresOpen] = useState(false);
  const [partialsOpen, setPartialsOpen] = useState(false);
  const hasFailures = !!source.failedCount && source.failedCount > 0;
  const partials = source.partialFiles ?? [];
  const detail = source.progressDetail;
  const pct =
    source.progress != null ? Math.min(100, Math.max(0, Math.round(source.progress * 100))) : null;

  return (
    <div className="border-b border-border/60 py-4 last:border-b-0">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2">
        <div className="min-w-40 flex-1 basis-40">
          <div className="flex items-center gap-2">
            <span className="truncate text-sm font-semibold">{source.displayName}</span>
            {source.health === "indexing" && (
              <span className="shrink-0 font-mono text-[10px] tracking-wide text-accent uppercase">
                ● indexing
              </span>
            )}
            {source.health === "queued" && (
              <StatusBadge tone="neutral" className="shrink-0">
                Queued
              </StatusBadge>
            )}
            {source.health === "pending" && (
              <StatusBadge tone="neutral" className="shrink-0">
                Not started
              </StatusBadge>
            )}
            {source.health === "failed" && (
              <StatusBadge tone="danger" className="shrink-0">
                Failed
              </StatusBadge>
            )}
          </div>
          <p className="truncate font-mono text-[11px] text-muted-foreground" title={source.path}>
            {source.path}
          </p>
          {source.health === "failed" && source.errorMessage && (
            <p className="mt-1 text-xs text-destructive">{source.errorMessage}</p>
          )}

          {/* Live detail while indexing. A determinate bar appears only once
              discovery has produced a total worth dividing by; before that the
              stage line alone carries the "something is happening" signal,
              rather than a bar pinned at 0% that reads as stuck. */}
          {source.health === "indexing" && detail && (
            <div className="mt-2 flex flex-col gap-1">
              {pct != null && (
                <div
                  className="h-1 w-full overflow-hidden rounded-full bg-muted"
                  role="progressbar"
                  aria-valuenow={pct}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-label={`Indexing ${source.displayName}`}
                >
                  <div
                    className="h-full bg-accent transition-[width] duration-500"
                    style={{ width: `${pct}%` }}
                  />
                </div>
              )}
              <div className="flex flex-wrap items-center gap-x-2 text-[11px] text-muted-foreground">
                {detail.currentStage && (
                  <span className="font-medium text-foreground">{detail.currentStage}</span>
                )}
                {detail.total > 0 && (
                  <span>
                    {detail.completed} of {detail.total} files
                  </span>
                )}
                {detail.etaSeconds != null && (
                  <span>· {formatDuration(detail.etaSeconds)} left</span>
                )}
              </div>
              {detail.currentFile && (
                <p
                  className="truncate font-mono text-[11px] text-muted-foreground"
                  title={detail.currentFile}
                >
                  {fileNameOf(detail.currentFile)}
                </p>
              )}
            </div>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-3">
          {source.health === "up-to-date" && (
            <div className="text-right text-xs text-muted-foreground">
              {source.documentCount != null && (
                <div>
                  {source.documentCount} document{source.documentCount !== 1 ? "s" : ""}
                </div>
              )}
              {synced && <div>Synced {synced}</div>}
            </div>
          )}

          <div className="flex items-center gap-1">
            {/* Pending's first-ever start reuses the same onSync handler
                (useLibrary's sync()) that re-indexing an already-indexed
                source uses -- both resolve to "start now, or queue if the
                engine is busy," which is exactly what a first start needs
                too. A text button here, not the icon-only Sync button below
                (hidden for this state): this is the primary action on this
                row, not a secondary one. */}
            {source.health === "pending" ? (
              <Button size="sm" onClick={onSync} disabled={busy} className="gap-1.5">
                <PlayIcon className="size-3.5" aria-hidden="true" />
                Start indexing
              </Button>
            ) : (
              <IconButton
                label="Sync now"
                size="icon-sm"
                onClick={onSync}
                disabled={busy || source.health === "indexing" || source.health === "queued"}
              >
                <RefreshCwIcon aria-hidden="true" />
              </IconButton>
            )}
            <IconButton
              label={
                busy
                  ? `Removing ${source.isFolder === false ? "file" : "folder"}`
                  : `Remove ${source.isFolder === false ? "file" : "folder"}`
              }
              size="icon-sm"
              onClick={onRemoveRequest}
              disabled={busy}
            >
              {busy ? (
                <Loader2Icon className="animate-spin" aria-hidden="true" />
              ) : (
                <XIcon aria-hidden="true" />
              )}
            </IconButton>
          </div>
        </div>
      </div>

      {hasFailures && (
        <div className="mt-2">
          <button
            type="button"
            onClick={() => setFailuresOpen((v) => !v)}
            aria-expanded={failuresOpen}
            className="flex items-center gap-1 font-mono text-[11px] text-destructive"
          >
            <ChevronDownIcon
              className={cn("size-3 transition-transform", failuresOpen && "rotate-180")}
              aria-hidden="true"
            />
            {source.failedCount} file{source.failedCount !== 1 ? "s" : ""} failed
          </button>
          {failuresOpen && (
            <ul className="mt-1.5 space-y-1 border-l border-destructive/30 pl-3">
              {source.failedFiles?.map((f) => (
                <li key={f.path} className="text-xs">
                  <span className="font-medium text-foreground">{fileNameOf(f.path)}</span>
                  <span className="text-muted-foreground"> — {f.reason}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Partial success is a WARNING, not an error: these documents indexed
          and are searchable -- only some of their images' content is missing.
          Toned apart from the destructive failure list above so the two read
          as different severities rather than one longer error. */}
      {partials.length > 0 && (
        <div className="mt-2">
          <button
            type="button"
            onClick={() => setPartialsOpen((v) => !v)}
            aria-expanded={partialsOpen}
            className="flex items-center gap-1 font-mono text-[11px] text-warning"
          >
            <ChevronDownIcon
              className={cn("size-3 transition-transform", partialsOpen && "rotate-180")}
              aria-hidden="true"
            />
            <ImageOffIcon className="size-3" aria-hidden="true" />
            {partials.length} document{partials.length !== 1 ? "s" : ""} missing image content
          </button>
          {partialsOpen && (
            <ul className="mt-1.5 space-y-1 border-l border-warning/30 pl-3">
              {partials.map((f) => (
                <li key={f.path} className="text-xs">
                  <span className="font-medium text-foreground">{fileNameOf(f.path)}</span>
                  <span className="text-muted-foreground">
                    {" "}
                    — {f.totalImages - f.failedImages} of {f.totalImages} images indexed
                  </span>
                  {f.reason && (
                    // title keeps the raw provider message reachable for
                    // anyone debugging, without putting it on screen.
                    <p
                      className="mt-0.5 line-clamp-2 text-[11px] text-muted-foreground"
                      title={f.reason}
                    >
                      {humanizeImageError(f.reason)}
                    </p>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
