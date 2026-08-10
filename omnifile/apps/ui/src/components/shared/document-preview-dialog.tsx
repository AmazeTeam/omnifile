import { useCallback, useEffect, useRef, useState } from "react";
import { ChevronLeft, ChevronRight, ExternalLink } from "lucide-react";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { renderPage, type RenderedPage } from "@/lib/api/real-preview";
import { platform } from "@/lib/platform";
import { runPlatformAction } from "@/lib/platform-action";

/**
 * Opens an indexed document at the passage a result or citation points at,
 * highlighted.
 *
 * Handing the path to the OS viewer opens page one with nothing marked,
 * leaving the reader to hunt for the sentence they just clicked. The page is
 * rendered by the backend instead (it owns the document engine and the stored
 * chunk text) and shown here; opening the file properly is still one click
 * away.
 *
 * Shared by Ask (citations) and Search (results) -- both point at a passage
 * inside an indexed document, so both want the same thing when clicked.
 */

/** The minimum a caller needs to supply to preview a passage. */
export interface PreviewTarget {
  path: string;
  /** 1-based page the passage was indexed on. Only a hint -- see below. */
  pageNumber?: number;
  jobId?: string;
  /**
   * The passage itself, when the caller already has it. Worth passing: it
   * lets the server locate the text directly instead of relying on the
   * stored page number, which is exact for PDFs but not for the office
   * formats, where the extractor paginates on its own scale.
   */
  text?: string;
  /**
   * The only two fields worth showing from Search's old Inspector panel
   * (docs/DESIGN_PRINCIPLES.md) -- everything else there (path, modified
   * date, file type) is either already visible elsewhere or not worth a
   * permanently-visible panel. Optional: Ask's citations don't carry
   * indexedAt at all, and reuse this same dialog with these left undefined.
   */
  indexedAt?: string;
  sectionTitle?: string;
}

interface DocumentPreviewDialogProps {
  target: PreviewTarget | null;
  onOpenChange: (open: boolean) => void;
}

function fileNameOf(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

function formatIndexedAt(iso: string | undefined): string | null {
  if (!iso) return null;
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(new Date(iso));
}

export function DocumentPreviewDialog({ target, onOpenChange }: DocumentPreviewDialogProps) {
  const [rendered, setRendered] = useState<RenderedPage | null>(null);
  const [error, setError] = useState<string | null>(null);
  // Seeded true when there's something to fetch on mount, same trick as
  // `request` below -- avoids needing an effect to flip it on the first
  // render (see react-hooks/set-state-in-effect).
  const [loading, setLoading] = useState(() => !!target?.path);

  /**
   * What to fetch, kept separate from what came back.
   *
   * `anchor` means "find the passage": the request carries the jobId/text and
   * the server may render a different page than asked for, because a stored
   * page number is only a hint outside PDFs. Feeding that answer back in as
   * the next request is what broke .pptx citations -- the returned number is
   * on the render scale, and re-sending it resolved a *different* chunk on
   * the index scale, so the view jumped somewhere unrelated. PDFs hid it by
   * having both scales agree.
   *
   * Page turns are therefore plain, anchorless requests for an absolute page:
   * once the reader navigates away they want that page, not another hunt for
   * the passage.
   *
   * Seeded from the target rather than reset by an effect, so opening does
   * not fire a throwaway render of page 1 first. Callers remount this per
   * target (see their `key`), so the initialiser is enough.
   */
  const [request, setRequest] = useState<{ page: number; anchor: boolean }>(() => ({
    page: target?.pageNumber ?? 1,
    anchor: true,
  }));

  const objectUrlRef = useRef<string | null>(null);
  const path = target?.path ?? null;

  useEffect(() => {
    if (!path) return;

    const controller = new AbortController();

    renderPage({
      path,
      page: request.page,
      jobId: request.anchor ? target?.jobId : undefined,
      text: request.anchor ? target?.text : undefined,
      signal: controller.signal,
    })
      .then((result) => {
        // Free the previous page's blob before replacing it; without this each
        // page turn leaks an object URL for the lifetime of the session.
        if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
        objectUrlRef.current = result.imageUrl;
        setRendered(result);
        setError(null);
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setError(cause instanceof Error ? cause.message : "Couldn't render that page.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [path, request, target?.jobId, target?.text]);

  useEffect(
    () => () => {
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    },
    []
  );

  // Steps from the page actually on screen, not from what was last requested:
  // the two differ whenever the server relocated to find the passage.
  const step = useCallback(
    (delta: number) => {
      const total = rendered?.pageCount ?? 1;
      const current = rendered?.page ?? 1;
      const next = Math.min(Math.max(current + delta, 1), total);
      if (next !== current) {
        setLoading(true);
        setRequest({ page: next, anchor: false });
      }
    },
    [rendered?.page, rendered?.pageCount]
  );

  useEffect(() => {
    if (!target) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "ArrowLeft") step(-1);
      if (event.key === "ArrowRight") step(1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [target, step]);

  const pageCount = rendered?.pageCount ?? 1;
  const currentPage = rendered?.page ?? request.page;
  // Only meaningful while still showing the passage's own page. Once the
  // reader pages away there is nothing to highlight and nothing went wrong,
  // so saying "couldn't find it" there would be plainly false.
  const notFound = rendered !== null && rendered.highlights === 0 && request.anchor;
  const indexedAt = formatIndexedAt(target?.indexedAt);
  const location = [
    target?.pageNumber != null ? `Page ${target.pageNumber}` : null,
    target?.sectionTitle ?? null,
  ].filter((part): part is string => part !== null);

  return (
    <Dialog open={target !== null} onOpenChange={onOpenChange}>
      {/* Near-fullscreen: this is a document reader, and the previous size
          left a rendered page too small to actually read. */}
      <DialogContent className="flex h-[94vh] w-[96vw] max-w-[1800px] flex-col gap-0 p-0 sm:max-w-[96vw]">
        <DialogHeader className="border-b border-border px-5 py-3">
          <DialogTitle className="truncate text-base">
            {path ? fileNameOf(path) : "Preview"}
          </DialogTitle>
          <DialogDescription className="text-xs">
            {notFound
              ? "Couldn't find that passage in this document."
              : request.anchor
                ? "The passage you selected is highlighted."
                : "Browsing the document."}
          </DialogDescription>
          {/* The only two fields worth carrying over from Search's old
              Inspector panel (docs/DESIGN_PRINCIPLES.md) -- where in the
              document the match sits, and when it was indexed. Absent for
              Ask's citations (no indexedAt) or a page-only preview with no
              location, in which case this row doesn't render at all. */}
          {(location.length > 0 || indexedAt) && (
            <div className="flex items-center gap-2 font-mono text-[0.68rem] text-muted-foreground">
              {location.length > 0 && <span>{location.join(" · ")}</span>}
              {location.length > 0 && indexedAt && <span aria-hidden="true">·</span>}
              {indexedAt && <span>Indexed {indexedAt}</span>}
            </div>
          )}
        </DialogHeader>

        <div className="flex min-h-0 flex-1 items-center justify-center overflow-auto bg-muted/30 p-4">
          {error ? (
            <p className="text-sm text-destructive">{error}</p>
          ) : loading && !rendered ? (
            <Skeleton className="h-full w-[70%]" />
          ) : rendered ? (
            <img
              src={rendered.imageUrl}
              alt={`Page ${rendered.page} of ${fileNameOf(path ?? "")}`}
              className="max-h-full max-w-full object-contain shadow-sm"
            />
          ) : null}
        </div>

        <div className="flex items-center gap-2 border-t border-border px-5 py-3">
          <Button
            variant="outline"
            size="sm"
            onClick={() => step(-1)}
            disabled={loading || currentPage <= 1}
          >
            <ChevronLeft className="size-4" aria-hidden="true" />
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => step(1)}
            disabled={loading || currentPage >= pageCount}
          >
            Next
            <ChevronRight className="size-4" aria-hidden="true" />
          </Button>
          <span className="text-xs text-muted-foreground tabular-nums">
            {rendered ? `Page ${rendered.page} of ${pageCount}` : "…"}
          </span>
          <div className="flex-1" />
          <Button
            variant="ghost"
            size="sm"
            disabled={!path}
            onClick={() =>
              path &&
              void runPlatformAction(() => platform.openFile({ path }), "open the file")
            }
          >
            <ExternalLink className="size-4" aria-hidden="true" />
            Open file
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}
