import { useCallback, useEffect, useState } from "react";
import { PanelRightIcon, PlusIcon } from "lucide-react";

import { IconButton } from "@/components/shared/icon-button";
import { Button } from "@/components/ui/button";
import { ChatRow } from "@/features/ask/components/ChatRow";
import { DeleteChatDialog } from "@/features/ask/components/DeleteChatDialog";
import { useChats } from "@/features/ask/hooks/use-chats";
import type { ChatSummary } from "@/lib/api/types";
import { cn } from "@/lib/utils";
import { useUIStore } from "@/state/ui-store";

/**
 * The right-side chat tray -- structurally mirrors NavRail.tsx (bespoke
 * pointer-drag resize + useUIStore-backed collapse + persisted width/state),
 * the one real, currently-live collapsible-panel implementation in this
 * codebase, rather than introducing a Sheet/drawer primitive or the
 * installed-but-unused react-resizable-panels for the first time here.
 * Mirrored, not copied: flush against the *right* edge, resize handle on
 * its *left* edge, drag math uses `window.innerWidth - e.clientX` since the
 * tray's own width is measured from the window's right edge inward.
 */
export function ChatTray() {
  const collapsed = useUIStore((s) => s.chatTrayCollapsed);
  const toggleTray = useUIStore((s) => s.toggleChatTray);
  const trayWidth = useUIStore((s) => s.chatTrayWidth);
  const setTrayWidth = useUIStore((s) => s.setChatTrayWidth);
  const [resizing, setResizing] = useState(false);
  const [pendingDelete, setPendingDelete] = useState<ChatSummary | null>(null);
  const [deleting, setDeleting] = useState(false);

  const { chats, activeChatId, selectChat, createNewChat, deleteChat } = useChats();

  const handlePointerDown = useCallback(
    (event: React.PointerEvent) => {
      if (collapsed) return;
      event.preventDefault();
      setResizing(true);

      function onPointerMove(e: PointerEvent) {
        setTrayWidth(window.innerWidth - e.clientX);
      }
      function onPointerUp() {
        setResizing(false);
        window.removeEventListener("pointermove", onPointerMove);
        window.removeEventListener("pointerup", onPointerUp);
      }
      window.addEventListener("pointermove", onPointerMove);
      window.addEventListener("pointerup", onPointerUp);
    },
    [collapsed, setTrayWidth]
  );

  useEffect(() => () => setResizing(false), []);

  // Ctrl/Cmd+Shift+\ -- distinct from NavRail's own Ctrl+\, symmetric intent
  // (toggle the panel on the other side of the window).
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey) || !event.shiftKey) return;
      if (event.key !== "\\" && event.code !== "Backslash") return;
      event.preventDefault();
      toggleTray();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [toggleTray]);

  async function handleConfirmDelete() {
    if (!pendingDelete) return;
    setDeleting(true);
    const ok = await deleteChat(pendingDelete.id);
    setDeleting(false);
    if (ok) setPendingDelete(null);
  }

  return (
    <>
      <aside
        style={collapsed ? undefined : { width: trayWidth }}
        className={cn(
          "relative flex h-full flex-col gap-3 border-l border-sidebar-border bg-sidebar p-3 text-sidebar-foreground",
          !resizing && "transition-[width] duration-base ease-standard",
          collapsed && "w-16"
        )}
      >
        <div className={cn("flex items-center", collapsed ? "justify-center" : "justify-between")}>
          {!collapsed && <span className="text-sm font-semibold">Chats</span>}
          <IconButton
            label={collapsed ? "Expand chats" : "Collapse chats"}
            size="icon-sm"
            tooltip={false}
            onClick={toggleTray}
          >
            <PanelRightIcon aria-hidden="true" />
          </IconButton>
        </div>

        {collapsed ? (
          // justify-center matches the header row above -- without it this
          // button (no wrapping row of its own) sits flush left instead of
          // centered on the same vertical line as the collapse toggle.
          <div className="flex justify-center">
            <IconButton
              label="New chat"
              size="icon-sm"
              variant="outline"
              tooltip={false}
              onClick={createNewChat}
            >
              <PlusIcon aria-hidden="true" />
            </IconButton>
          </div>
        ) : (
          <Button variant="outline" size="sm" onClick={createNewChat} className="w-full justify-start gap-2">
            <PlusIcon aria-hidden="true" />
            New chat
          </Button>
        )}

        {!collapsed && (
          <div className="flex min-h-0 flex-1 flex-col gap-0.5 overflow-y-auto">
            {chats.length === 0 ? (
              <p className="mt-4 px-2 text-center text-xs text-sidebar-foreground/50">
                No chats yet. Ask a question to start one.
              </p>
            ) : (
              chats.map((chat) => (
                <ChatRow
                  key={chat.id}
                  chat={chat}
                  active={chat.id === activeChatId}
                  onSelect={() => void selectChat(chat.id)}
                  onDeleteRequest={() => setPendingDelete(chat)}
                />
              ))
            )}
          </div>
        )}

        {!collapsed && (
          <div
            role="separator"
            aria-orientation="vertical"
            aria-label="Resize chat tray"
            onPointerDown={handlePointerDown}
            className={cn(
              "absolute top-0 left-0 h-full w-1 shrink-0 cursor-col-resize touch-none",
              "hover:bg-ring/50",
              resizing && "bg-ring/50"
            )}
          />
        )}
      </aside>

      <DeleteChatDialog
        chat={pendingDelete}
        pending={deleting}
        onConfirm={handleConfirmDelete}
        onOpenChange={(open) => !open && setPendingDelete(null)}
      />
    </>
  );
}
