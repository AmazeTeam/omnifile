import { SquareIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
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
 * Persistent, bottom-anchored, solid (never frosted -- it's a structural
 * surface, same rule as the workspace). Growth: one line at rest, autogrow
 * via the shared Textarea's native `field-sizing: content` up to ~5 lines
 * (max-h-[132px]), then scrolls internally rather than growing further.
 * See the frozen visual spec's "Composer behavior" section.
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

  return (
    <div className="flex items-end gap-2 border-t border-border bg-card px-5 py-4">
      <Textarea
        value={value}
        onChange={(e) => onValueChange(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Ask about your documents…"
        aria-label="Ask a question"
        rows={1}
        disabled={disabled}
        className={cn(
          "min-h-11 max-h-[132px] resize-none overflow-y-auto rounded-xl border-input bg-background py-2.5 text-sm shadow-none"
        )}
      />
      {isStreaming ? (
        <Button variant="outline" onClick={onCancel} className="shrink-0 gap-1.5">
          <SquareIcon className="size-3 fill-current" aria-hidden="true" />
          Stop
          <kbd className="ml-0.5 rounded border border-border bg-muted px-1 font-mono text-[10px] text-muted-foreground">
            Esc
          </kbd>
        </Button>
      ) : (
        <Button onClick={onSubmit} disabled={disabled || !value.trim()} className="shrink-0">
          Ask
        </Button>
      )}
    </div>
  );
}
