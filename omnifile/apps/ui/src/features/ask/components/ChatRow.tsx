import { Trash2Icon } from "lucide-react";

import { IconButton } from "@/components/shared/icon-button";
import type { ChatSummary } from "@/lib/api/types";
import { cn, formatRelativeTime } from "@/lib/utils";

interface ChatRowProps {
  chat: ChatSummary;
  active: boolean;
  onSelect: () => void;
  onDeleteRequest: () => void;
}

/** One row in the chat tray. Delete reveals on hover/focus rather than
 * sitting permanently visible next to every row -- with a tray potentially
 * holding many chats, a trash icon on every single row reads as visual
 * noise; group-focus-within keeps it reachable for keyboard navigation,
 * not just a mouse hover. */
export function ChatRow({ chat, active, onSelect, onDeleteRequest }: ChatRowProps) {
  return (
    <div
      className={cn(
        "group flex items-center gap-1 rounded-lg px-2 py-1.5 text-left transition-colors duration-fast ease-standard",
        active
          ? "bg-sidebar-accent text-sidebar-accent-foreground"
          : "text-sidebar-foreground/80 hover:bg-sidebar-accent/60"
      )}
    >
      <button type="button" onClick={onSelect} className="min-w-0 flex-1 text-left">
        <div className="truncate text-sm font-medium">{chat.title}</div>
        <div className="truncate text-[11px] text-sidebar-foreground/50">
          {formatRelativeTime(chat.updatedAt)}
        </div>
      </button>
      <IconButton
        label={`Delete "${chat.title}"`}
        size="icon-sm"
        tooltip={false}
        onClick={onDeleteRequest}
        className="shrink-0 opacity-0 group-hover:opacity-100 group-focus-within:opacity-100"
      >
        <Trash2Icon aria-hidden="true" />
      </IconButton>
    </div>
  );
}
