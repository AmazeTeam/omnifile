import { FileIcon, FolderIcon, Loader2Icon, TriangleAlertIcon, XIcon } from "lucide-react";

import { IconButton } from "@/components/shared/icon-button";
import type { Attachment } from "@/features/ask/state/attachments-store";
import { cn } from "@/lib/utils";

interface AttachmentChipProps {
  attachment: Attachment;
  onRemove: () => void;
}

/**
 * One removable pill above AskComposer -- a file/folder attached to the
 * scope of whichever question is about to be sent. Three states mirror
 * useAttachmentsStore's Attachment.status: resolving (spinner, name only,
 * doc count not known yet), resolved (doc count for folders, since "3 docs"
 * is the useful signal a folder chip needs), error (the resolve call failed
 * or the path matched nothing indexed -- still removable, never silently
 * dropped).
 */
export function AttachmentChip({ attachment, onRemove }: AttachmentChipProps) {
  const isError = attachment.status === "error" || (attachment.status === "resolved" && attachment.docCount === 0);

  return (
    <div
      className={cn(
        "flex max-w-56 items-center gap-1.5 rounded-full border bg-muted/60 py-1 pr-1 pl-2.5 text-xs",
        isError ? "border-destructive/40 text-destructive" : "border-border text-foreground"
      )}
      title={attachment.path}
    >
      {attachment.status === "resolving" ? (
        <Loader2Icon className="size-3.5 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
      ) : isError ? (
        <TriangleAlertIcon className="size-3.5 shrink-0" aria-hidden="true" />
      ) : attachment.isFolder ? (
        <FolderIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      ) : (
        <FileIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      )}

      <span className="min-w-0 truncate font-medium">{attachment.name}</span>

      {attachment.status === "resolved" && attachment.isFolder && (
        <span className="shrink-0 text-muted-foreground">
          {attachment.docCount} doc{attachment.docCount !== 1 ? "s" : ""}
        </span>
      )}
      {attachment.status === "resolved" && attachment.docCount === 0 && (
        <span className="shrink-0">not indexed</span>
      )}
      {attachment.status === "error" && <span className="shrink-0">failed</span>}

      <IconButton
        label={`Remove ${attachment.name}`}
        size="icon-sm"
        onClick={onRemove}
        className="size-5 shrink-0"
      >
        <XIcon className="size-3" aria-hidden="true" />
      </IconButton>
    </div>
  );
}
