import { useState } from "react";
import { ChevronDownIcon, Loader2Icon, RefreshCwIcon, XIcon } from "lucide-react";

import { IconButton } from "@/components/shared/icon-button";
import { StatusBadge } from "@/components/shared/status-badge";
import type { LibrarySource } from "@/lib/api";
import { cn } from "@/lib/utils";

interface LibrarySourceRowProps {
  source: LibrarySource;
  onSync: () => void;
  onRemoveRequest: () => void;
  /** True while this row's removal is in flight -- actions stay disabled so
   * a slow cancel-and-remove can't be triggered twice. */
  busy?: boolean;
}

function formatRelative(iso: string | undefined): string | null {
  if (!iso) return null;
  const diffMs = Date.now() - new Date(iso).getTime();
  const minutes = Math.round(diffMs / 60_000);
  if (minutes < 1) return "just now";
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 24) return `${hours}h ago`;
  const days = Math.round(hours / 24);
  return `${days}d ago`;
}

function fileNameOf(path: string): string {
  return path.split(/[\\/]/).filter(Boolean).pop() ?? path;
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
  const synced = formatRelative(source.lastIndexedAt);
  const [failuresOpen, setFailuresOpen] = useState(false);
  const hasFailures = !!source.failedCount && source.failedCount > 0;

  return (
    <div className="border-b border-border/60 py-3 last:border-b-0">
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
        </div>

        <div className="flex shrink-0 items-center gap-3">
          {source.health === "up-to-date" && (
            <div className="text-right text-xs text-muted-foreground">
              {source.documentCount != null && <div>{source.documentCount} documents</div>}
              {synced && <div>Synced {synced}</div>}
            </div>
          )}

          <div className="flex items-center gap-1">
            <IconButton
              label="Sync now"
              size="icon-sm"
              onClick={onSync}
              disabled={busy || source.health === "indexing" || source.health === "queued"}
            >
              <RefreshCwIcon aria-hidden="true" />
            </IconButton>
            <IconButton
              label={busy ? "Removing folder" : "Remove folder"}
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
    </div>
  );
}
