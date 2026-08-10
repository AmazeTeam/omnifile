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
    <div
      className={cn(
        "flex w-full items-end gap-2 rounded-2xl border border-border bg-card p-2.5 shadow-[var(--shadow-md)]",
        "transition-[box-shadow,border-color] duration-base ease-standard",
        "has-[textarea:focus-visible]:border-ring has-[textarea:focus-visible]:ring-3 has-[textarea:focus-visible]:ring-ring/20"
      )}
    >
      <Textarea
        id="ask-input"
        value={value}
        onChange={(e) => onValueChange(e.target.value)}
        onKeyDown={handleKeyDown}
        placeholder="Ask about your documents…"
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
  );
}
