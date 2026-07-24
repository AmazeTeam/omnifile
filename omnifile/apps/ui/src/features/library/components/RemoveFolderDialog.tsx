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
 */
export function RemoveFolderDialog({ source, onConfirm, onOpenChange }: RemoveFolderDialogProps) {
  return (
    <Dialog open={source !== null} onOpenChange={onOpenChange}>
      <DialogContent>
        <DialogHeader>
          <DialogTitle>Remove {source?.displayName}?</DialogTitle>
          <DialogDescription>
            Your original files are not deleted or modified. Their content will disappear from
            Search and Ask until this folder is added again.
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
            Remove folder
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
