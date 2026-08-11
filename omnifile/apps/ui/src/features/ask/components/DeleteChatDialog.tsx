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
import type { ChatSummary } from "@/lib/api/types";

interface DeleteChatDialogProps {
  chat: ChatSummary | null;
  onConfirm: () => void;
  onOpenChange: (open: boolean) => void;
  /** True while the DELETE is in flight. */
  pending?: boolean;
}

/**
 * The one destructive action in the chat tray -- controlled (not
 * DialogTrigger-based) so any row's delete button can open it while
 * tracking which chat is pending, same convention Library's
 * RemoveFolderDialog uses for the identical reason (one dialog instance
 * serving an entire list, not one per row).
 */
export function DeleteChatDialog({
  chat,
  onConfirm,
  onOpenChange,
  pending = false,
}: DeleteChatDialogProps) {
  return (
    <Dialog
      open={chat !== null}
      // Don't let Esc/overlay dismiss mid-request -- the delete continues
      // either way, and a closed dialog would hide that it's still running.
      onOpenChange={(open) => !pending && onOpenChange(open)}
    >
      <DialogContent showCloseButton={!pending}>
        <DialogHeader>
          <DialogTitle>Delete "{chat?.title}"?</DialogTitle>
          <DialogDescription>
            All messages in this chat will be deleted. This cannot be undone.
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
            {pending ? "Deleting…" : "Delete chat"}
          </Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
