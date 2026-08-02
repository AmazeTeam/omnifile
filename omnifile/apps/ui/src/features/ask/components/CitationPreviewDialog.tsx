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
import type { Citation } from "@/lib/api/types";

/**
 * Opens a cited document at the passage the answer used, highlighted.
 *
 * Clicking a source used to hand the path to the OS viewer, which opens page
 * one with nothing marked — leaving the reader to find the sentence the answer
 * had just quoted. The page is rendered by the backend instead (it owns the
 * PDF engine and the stored chunk text) and shown here; opening the file
 * properly is still one click away.
 */

interface CitationPreviewDialogProps {
  citation: Citation | null;
  onOpenChange: (open: boolean) => void;
}

function fileNameOf(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

export function CitationPreviewDialog({
  citation,
  onOpenChange,
}: CitationPreviewDialogProps) {
  const [rendered, setRendered] = useState<RenderedPage | null>(null);
  // Seeded from the citation rather than reset by an effect: starting at 1 and
  // correcting afterwards fires a throwaway render of page 1 on every open --
  // a real cost, since each render opens and rasterises the PDF server-side --
  // and flashes "not on this page" before the right page arrives. The parent
  // remounts this per citation (see its `key`), so the initialiser is enough.
  const [page, setPage] = useState(() => citation?.pageNumber ?? 1);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const objectUrlRef = useRef<string | null>(null);
  const path = citation?.path ?? null;

  useEffect(() => {
    if (!path) return;

    const controller = new AbortController();
    setLoading(true);
    setError(null);

    renderPage({
      path,
      page,
      jobId: citation?.jobId,
      signal: controller.signal,
    })
      .then((result) => {
        // Free the previous page's blob before replacing it; without this each
        // page turn leaks an object URL for the lifetime of the tab.
        if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
        objectUrlRef.current = result.imageUrl;

        setRendered(result);
        setPage(result.page);
      })
      .catch((cause: unknown) => {
        if (controller.signal.aborted) return;
        setError(cause instanceof Error ? cause.message : "Couldn't render that page.");
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });

    return () => controller.abort();
  }, [path, page, citation?.jobId]);

  useEffect(
    () => () => {
      if (objectUrlRef.current) URL.revokeObjectURL(objectUrlRef.current);
      objectUrlRef.current = null;
    },
    []
  );

  const step = useCallback(
    (delta: number) => {
      setPage((current) => {
        const total = rendered?.pageCount ?? 1;
        return Math.min(Math.max(current + delta, 1), total);
      });
    },
    [rendered?.pageCount]
  );

  useEffect(() => {
    if (!citation) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "ArrowLeft") step(-1);
      if (event.key === "ArrowRight") step(1);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [citation, step]);

  const pageCount = rendered?.pageCount ?? 1;
  const notFound = rendered !== null && rendered.highlights === 0;

  return (
    <Dialog open={citation !== null} onOpenChange={onOpenChange}>
      <DialogContent className="flex h-[86vh] max-w-5xl flex-col gap-0 p-0">
        <DialogHeader className="border-b border-border px-5 py-3">
          <DialogTitle className="truncate text-base">
            {path ? fileNameOf(path) : "Preview"}
          </DialogTitle>
          <DialogDescription className="text-xs">
            {notFound
              ? "The cited passage isn't on this page."
              : "The passage this answer cited is highlighted."}
          </DialogDescription>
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
            disabled={loading || page <= 1}
          >
            <ChevronLeft className="size-4" aria-hidden="true" />
            Previous
          </Button>
          <Button
            variant="outline"
            size="sm"
            onClick={() => step(1)}
            disabled={loading || page >= pageCount}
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
