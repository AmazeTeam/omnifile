import { FileIcon, FolderIcon, Loader2Icon, TriangleAlertIcon, XIcon } from "lucide-react";

import { IconButton } from "@/components/shared/icon-button";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { Attachment } from "@/features/ask/state/attachments-store";
import { cn } from "@/lib/utils";

interface AttachmentChipProps {
  attachment: Attachment;
  onRemove: () => void;
  onIndex: () => void;
}

/**
 * One removable pill above AskComposer -- a file/folder attached to the
 * scope of whichever question is about to be sent. States mirror
 * useAttachmentsStore's Attachment.status: resolving (spinner, name only,
 * doc count not known yet), resolved (doc count for folders, since "3 docs"
 * is the useful signal a folder chip needs; a resolved-but-zero-doc-count
 * item is offered an "Index" action -- see below), indexing (spinner, real
 * POST /index kicked off, same pipeline Library uses), error (the resolve
 * call failed, or indexing itself failed -- still removable, never silently
 * dropped).
 */
export function AttachmentChip({ attachment, onRemove, onIndex }: AttachmentChipProps) {
  const notIndexed = attachment.status === "resolved" && attachment.docCount === 0;
  const isError = attachment.status === "error" || notIndexed;

  return (
    <div
      className={cn(
        "flex max-w-72 items-center gap-1.5 rounded-full border bg-muted/60 py-1 pr-1 pl-2.5 text-xs",
        isError ? "border-destructive/40 text-destructive" : "border-border text-foreground"
      )}
      title={attachment.path}
    >
      {attachment.status === "resolving" || attachment.status === "indexing" ? (
        <Loader2Icon className="size-3.5 shrink-0 animate-spin text-muted-foreground" aria-hidden="true" />
      ) : isError ? (
        <TriangleAlertIcon className="size-3.5 shrink-0" aria-hidden="true" />
      ) : attachment.isFolder ? (
        <FolderIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      ) : (
        <FileIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
      )}

      <span className="min-w-0 truncate font-medium">{attachment.name}</span>

      {attachment.status === "resolved" && attachment.isFolder && attachment.docCount > 0 && (
        <span className="shrink-0 text-muted-foreground">
          {attachment.docCount} doc{attachment.docCount !== 1 ? "s" : ""}
        </span>
      )}
      {attachment.status === "indexing" && <span className="shrink-0">indexing…</span>}
      {notIndexed && (
        <>
          <span className="shrink-0">not indexed</span>
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                variant="secondary"
                size="xs"
                className="h-5 shrink-0 px-1.5 text-[11px] font-semibold text-foreground underline decoration-dotted underline-offset-2"
                onClick={onIndex}
              >
                Index {attachment.isFolder ? "folder" : "file"}
              </Button>
            </TooltipTrigger>
            <TooltipContent>
              {attachment.isFolder
                ? "Indexes every supported file inside this folder, including subfolders."
                : "Indexes this one file."}
            </TooltipContent>
          </Tooltip>
        </>
      )}
      {attachment.status === "error" && <span className="shrink-0">{attachment.errorMessage ?? "failed"}</span>}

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
