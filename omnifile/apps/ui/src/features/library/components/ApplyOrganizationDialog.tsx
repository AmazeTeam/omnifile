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
import type { OrganizeFolder } from "@/lib/api/real-organize";

interface ApplyOrganizationDialogProps {
  /** The clusters about to be created; null keeps the dialog closed. */
  folders: OrganizeFolder[] | null;
  onConfirm: () => void;
  onOpenChange: (open: boolean) => void;
  /** True while the moves are in flight. */
  pending?: boolean;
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
  onConfirm,
  onOpenChange,
  pending = false,
}: ApplyOrganizationDialogProps) {
  const folderCount = folders?.length ?? 0;
  const fileCount = folders?.reduce((total, f) => total + f.files.length, 0) ?? 0;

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
              : `This creates ${folderCount} folder${folderCount === 1 ? "" : "s"} and moves ` +
                `${fileCount} file${fileCount === 1 ? "" : "s"} into ${
                  folderCount === 1 ? "it" : "them"
                }. Nothing is deleted, existing files are never overwritten, and you can undo ` +
                "this straight afterwards to put everything back."}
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
