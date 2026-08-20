import { useEffect } from "react";
import { FolderUpIcon, PaperclipIcon, SquareIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { IconButton } from "@/components/shared/icon-button";
import { Textarea } from "@/components/ui/textarea";
import { AttachmentChip } from "@/features/ask/components/AttachmentChip";
import { useAttachmentsStore } from "@/features/ask/state/attachments-store";
import { platform } from "@/lib/platform";
import { cn } from "@/lib/utils";

interface AskComposerProps {
  value: string;
  onValueChange: (value: string) => void;
  onSubmit: () => void;
  onCancel: () => void;
  onRecallLast: () => void;
  isStreaming: boolean;
  disabled?: boolean;
}

/**
 * Floating, centered, curvy -- matches Home's hero search box (same radius/
 * shadow/focus-ring language as its InputGroup) rather than a full-width
 * docked bar with a top border. Still bottom-anchored within the page's own
 * flex column (AskPage renders this after the scrolling transcript, so it
 * never scrolls away), just no longer flush against the window edge -- see
 * AskPage's wrapper for the bottom breathing room. Growth: one line at
 * rest, autogrow via the shared Textarea's native `field-sizing: content`
 * up to ~5 lines (max-h-[132px]), then scrolls internally rather than
 * growing further. See the frozen visual spec's "Composer behavior" section.
 */
export function AskComposer({
  value,
  onValueChange,
  onSubmit,
  onCancel,
  onRecallLast,
  isStreaming,
  disabled,
}: AskComposerProps) {
  const attachments = useAttachmentsStore((s) => s.attachments);
  const addPaths = useAttachmentsStore((s) => s.addPaths);
  const removeAttachment = useAttachmentsStore((s) => s.remove);
  const canAttach = platform.getPlatformCapabilities().canSelectFolder;

  // Files/folders dropped anywhere on the window while Ask is the active
  // page -- registered once, not per-render, since it's a global window
  // listener (see PlatformAdapter.onFilesDropped's docstring). The web
  // adapter's implementation never actually calls this handler.
  useEffect(() => {
    if (!canAttach) return;
    let cancelled = false;
    let unlisten: (() => void) | null = null;

    void platform.onFilesDropped((paths) => {
      void addPaths(paths);
    }).then((fn) => {
      if (cancelled) fn();
      else unlisten = fn;
    });

    return () => {
      cancelled = true;
      unlisten?.();
    };
  }, [canAttach, addPaths]);

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    // isComposing guards IME composition (Arabic, CJK, ...) -- Enter there
    // confirms a character candidate, it must never also submit the form.
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      onSubmit();
      return;
    }
    if (e.key === "Escape" && isStreaming) {
      e.preventDefault();
      onCancel();
      return;
    }
    if (e.key === "ArrowUp" && value === "") {
      e.preventDefault();
      onRecallLast();
    }
  }

  async function handleAddFiles() {
    const selected = await platform.selectFiles();
    if (selected.length > 0) await addPaths(selected.map((s) => s.path));
  }

  async function handleAddFolder() {
    const selected = await platform.selectFolder();
    if (selected) await addPaths([selected.path]);
  }

  const resolvedCount = attachments.filter((a) => a.status === "resolved" && a.docCount > 0).length;

  return (
    <div className="flex w-full flex-col gap-2">
      {attachments.length > 0 && (
        <div className="flex flex-col gap-1.5">
          {/* The scope this question will be restricted to -- see
              HybridSearchService._resolve_scope. Only counts attachments that
              actually resolved to indexed content; a failed/empty one is
              still shown as a chip (so it's obviously not silently ignored)
              but doesn't inflate this count. */}
          <span className="font-mono text-[11px] tracking-wide text-muted-foreground uppercase">
            Asking about: {resolvedCount} {resolvedCount === 1 ? "item" : "items"}
          </span>
          <div className="flex flex-wrap gap-1.5">
            {attachments.map((attachment) => (
              <AttachmentChip
                key={attachment.id}
                attachment={attachment}
                onRemove={() => removeAttachment(attachment.id)}
              />
            ))}
          </div>
        </div>
      )}

      <div
        className={cn(
          "flex w-full items-end gap-2 rounded-2xl border border-border bg-card p-2.5 shadow-[var(--shadow-md)]",
          "transition-[box-shadow,border-color] duration-base ease-standard",
          "has-[textarea:focus-visible]:border-ring has-[textarea:focus-visible]:ring-3 has-[textarea:focus-visible]:ring-ring/20"
        )}
      >
        {canAttach && (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <span>
                <IconButton
                  label="Attach files or folders"
                  size="icon-sm"
                  className="shrink-0 rounded-xl"
                  disabled={disabled}
                  tooltip={false}
                >
                  <PaperclipIcon aria-hidden="true" />
                </IconButton>
              </span>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start">
              <DropdownMenuItem onSelect={() => void handleAddFiles()}>
                <PaperclipIcon aria-hidden="true" />
                Add files…
              </DropdownMenuItem>
              <DropdownMenuItem onSelect={() => void handleAddFolder()}>
                <FolderUpIcon aria-hidden="true" />
                Add folder…
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        )}

        <Textarea
          id="ask-input"
          value={value}
          onChange={(e) => onValueChange(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder={
            resolvedCount > 0
              ? "Ask about the attached files…"
              : "Ask about your documents…"
          }
          aria-label="Ask a question"
          rows={1}
          disabled={disabled}
          className={cn(
            "min-h-9 max-h-[132px] resize-none overflow-y-auto border-0 bg-transparent px-1.5 py-1.5 text-sm shadow-none",
            "focus-visible:ring-0 focus-visible:ring-offset-0"
          )}
        />
        {isStreaming ? (
          <Button variant="outline" onClick={onCancel} className="shrink-0 gap-1.5 rounded-xl">
            <SquareIcon className="size-3 fill-current" aria-hidden="true" />
            Stop
            <kbd className="ml-0.5 rounded border border-border bg-muted px-1 font-mono text-[10px] text-muted-foreground">
              Esc
            </kbd>
          </Button>
        ) : (
          <Button
            onClick={onSubmit}
            disabled={disabled || !value.trim()}
            className="shrink-0 rounded-xl"
          >
            Ask
          </Button>
        )}
      </div>
    </div>
  );
}
