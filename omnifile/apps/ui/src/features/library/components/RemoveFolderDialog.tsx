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
export function RemoveFolderDialog({ source, onConfirm, onOpenChange }: RemoveFolderDialogProps) {
  const isIndexing = source?.health === "indexing";
  return (
    <Dialog open={source !== null} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>
            {isIndexing ? "Indexing is still in progress" : `Remove ${source?.displayName}?`}
          </DialogTitle>
          <DialogDescription>
            {isIndexing
              ? `Cancel indexing and remove ${source?.displayName}? Files already indexed before ` +
                "cancelling will be removed along with the rest. Your original files on disk are " +
                "not deleted or modified."
              : "Your original files are not deleted or modified. Their content will disappear " +
                "from Search and Ask until this folder is added again."}
          </DialogDescription>
        </DialogHeader>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="destructive"
            onClick={() => {
              onConfirm();
              onOpenChange(false);
            }}
          >
            {isIndexing ? "Cancel indexing and remove" : "Remove folder"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
