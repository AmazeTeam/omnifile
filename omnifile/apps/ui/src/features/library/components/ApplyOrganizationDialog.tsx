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
import type { OrganizeFolder, OrganizeSummary } from "@/lib/api/real-organize";

interface ApplyOrganizationDialogProps {
  /** The proposed tree; null keeps the dialog closed. */
  folders: OrganizeFolder[] | null;
  /**
   * The server's own counts. Preferred over anything derived from `folders`,
   * because the tree shows every file that was *classified* while only some of
   * them are actually moved -- files already in the right place, and files
   * whose classification was too weak to act on, are displayed but stay put.
   * Counting the tree would promise to move files this dialog will not touch.
   */
  summary?: OrganizeSummary | null;
  onConfirm: () => void;
  onOpenChange: (open: boolean) => void;
  /** True while the moves are in flight. */
  pending?: boolean;
}

/** Folders at every level, not just the roots the tree renders at the top. */
function countFolders(folders: OrganizeFolder[]): number {
  return folders.reduce((total, f) => total + 1 + countFolders(f.children), 0);
}

/**
 * Confirms the one action on this screen that moves the user's real files.
 *
 * Everything else in Organization is a proposal, so applying it needs to be
 * deliberate rather than a click away -- same controlled-dialog pattern as
 * RemoveFolderDialog. The copy states the exact counts instead of a vague
 * "organize your files", and says plainly that it is reversible: undo is a
 * real journal replay, not a hope.
 */
export function ApplyOrganizationDialog({
  folders,
  summary,
  onConfirm,
  onOpenChange,
  pending = false,
}: ApplyOrganizationDialogProps) {
  const folderCount = folders ? countFolders(folders) : 0;
  // Falls back to the tree total only when the server sent no summary (cloud,
  // or an older backend) -- an overcount is better than showing nothing, but
  // the server's number is the one that matches what will happen.
  const fileCount =
    summary?.moves ?? folders?.reduce((total, f) => total + f.totalFiles, 0) ?? 0;
  const untouched = (summary?.alreadyFiled ?? 0) + (summary?.needsReview ?? 0);

  return (
    <Dialog
      open={folders !== null}
      // The moves continue regardless of the dialog; closing mid-request would
      // just hide that they are still running.
      onOpenChange={(open) => !pending && onOpenChange(open)}
    >
      <DialogContent showCloseButton={!pending}>
        <DialogHeader>
          <DialogTitle>
            {pending ? "Organizing…" : `Move ${fileCount} file${fileCount === 1 ? "" : "s"}?`}
          </DialogTitle>
          <DialogDescription>
            {pending
              ? "Moving your files into the proposed folders. This can take a moment."
              : `This creates up to ${folderCount} folder${folderCount === 1 ? "" : "s"} and ` +
                `moves ${fileCount} file${fileCount === 1 ? "" : "s"} into ${
                  folderCount === 1 ? "it" : "them"
                }.` +
                (untouched > 0
                  ? ` ${untouched} other file${untouched === 1 ? "" : "s"} stay where ${
                      untouched === 1 ? "it is" : "they are"
                    }.`
                  : "") +
                " Nothing is deleted, existing files are never overwritten, and you can undo " +
                "this afterwards to put everything back."}
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)} disabled={pending}>
            Cancel
          </Button>
          <Button onClick={onConfirm} disabled={pending}>
            {pending && (
              <Loader2Icon className="size-3.5 shrink-0 animate-spin" aria-hidden="true" />
            )}
            {pending ? "Organizing…" : "Organize files"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
