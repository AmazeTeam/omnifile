import { Loader2Icon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { LibrarySource } from "@/lib/api";

interface RemoveFolderDialogProps {
  source: LibrarySource | null;
  onConfirm: () => void;
  onOpenChange: (open: boolean) => void;
  /** True while the DELETE is in flight. Cancelling blocks on in-flight VLM
   * calls returning, so this can run for tens of seconds -- without a visible
   * state the dialog just looks frozen. */
  pending?: boolean;
}

/**
 * The one destructive, irreversible action on this screen -- controlled
 * (not DialogTrigger-based) so Remove can open it per-row while tracking
 * which source is pending. Copy is explicit about what does and doesn't
 * happen: the original files on disk are untouched, only their indexed
 * content stops being searchable/askable.
 *
 * A source still ``indexing`` gets different copy and passes cancel: true --
 * removing it means stopping the active run first (see real-library.ts /
 * indexing.py's DELETE /index?cancel=true), not just deleting rows out from
 * under a worker thread that's still writing to them.
 */
export function RemoveFolderDialog({
  source,
  onConfirm,
  onOpenChange,
  pending = false,
}: RemoveFolderDialogProps) {
  const isIndexing = source?.health === "indexing";
  // Most sources are folders (Library's own "Add Folder" is the only
  // built-in entry point), but Ask's "Index this file" action can attach a
  // single file with no containing folder tracked at all -- copy reads
  // correctly for both rather than always saying "folder".
  const noun = source?.isFolder === false ? "file" : "folder";
  return (
    <Dialog
      open={source !== null}
      // Don't let Esc/overlay dismiss mid-request: the work continues either
      // way, and a closed dialog would hide that it's still running.
      onOpenChange={(open) => !pending && onOpenChange(open)}
    >
      <DialogContent showCloseButton={!pending}>
        <DialogHeader>
          <DialogTitle>
            {pending && isIndexing
              ? "Cancelling indexing…"
              : isIndexing
                ? "Indexing is still in progress"
                : `Remove ${source?.displayName}?`}
          </DialogTitle>
          <DialogDescription>
            {pending
              ? "Waiting for in-flight work to finish before removing. This can take a " +
                "few moments."
              : isIndexing
                ? `Cancel indexing and remove ${source?.displayName}? Files already indexed before ` +
                  "cancelling will be removed along with the rest. Your original files on disk are " +
                  "not deleted or modified."
                : `Your original ${noun === "file" ? "file is" : "files are"} not deleted or modified. ` +
                  `${noun === "file" ? "Its" : "Their"} content will disappear from Search and Ask ` +
                  `until this ${noun} is added again.`}
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={pending}>
            Cancel
          </Button>
          <Button variant="destructive" onClick={onConfirm} disabled={pending}>
            {pending && (
              <Loader2Icon className="size-3.5 shrink-0 animate-spin" aria-hidden="true" />
            )}
            {pending
              ? isIndexing
                ? "Cancelling…"
                : "Removing…"
              : isIndexing
                ? "Cancel indexing and remove"
                : `Remove ${noun}`}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
