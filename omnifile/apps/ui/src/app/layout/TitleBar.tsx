import { useEffect, useState } from "react";
import { isTauri } from "@tauri-apps/api/core";
import { getCurrentWindow } from "@tauri-apps/api/window";
import { Copy, Minus, Square, X } from "lucide-react";

import { cn } from "@/lib/utils";

/**
 * Replaces the native OS window frame (decorations: false in tauri.conf.json)
 * with one that actually belongs to the product: same height regardless of
 * platform, and -- the whole point -- recolors with light/dark automatically
 * because it's plain React using the app's existing --sidebar tokens, not a
 * native title bar color that would need a separate native (DWM/Win32) API
 * call per theme change.
 *
 * Web mode has no native frame to replace, so this renders nothing there --
 * checked once via isTauri(), not the fuller lib/platform adapter, since all
 * this needs is "are we inside a Tauri window at all."
 */
export function TitleBar() {
  // Synchronous and stable for the process's lifetime -- a runtime
  // feature-detection read, not state to derive inside an effect.
  const inTauri = isTauri();
  const [maximized, setMaximized] = useState(false);

  useEffect(() => {
    if (!inTauri) return;

    const appWindow = getCurrentWindow();
    appWindow.isMaximized().then(setMaximized);

    // No dependency on a single event name across platforms: resize is what
    // actually changes when maximize/restore/snap happens, so listening to
    // it (rather than guessing which of Tauri's maximize-specific events
    // fires where) keeps the icon correct regardless of how the state changed
    // -- button click, double-click the bar, or an OS snap shortcut.
    const unlistenPromise = appWindow.onResized(() => {
      appWindow.isMaximized().then(setMaximized);
    });

    return () => {
      unlistenPromise.then((unlisten) => unlisten());
    };
  }, [inTauri]);

  if (!inTauri) return null;

  const appWindow = getCurrentWindow();

  return (
    <div
      className={cn(
        // Solid chrome, same family as NavRail (docs/DESIGN_PRINCIPLES.md's
        // "Frost distribution": permanent structural surfaces stay solid) --
        // recolors with .dark purely because --sidebar/--sidebar-border are
        // theme tokens, no JS involved.
        "flex h-9 shrink-0 items-center border-b border-sidebar-border bg-sidebar text-sidebar-foreground select-none"
      )}
    >
      {/* The draggable region: everything except the button group. Buttons
          live outside this element so their own clicks aren't swallowed by
          the drag handler -- Tauri only starts a drag from a mousedown whose
          target carries this attribute. */}
      {/* No brand icon here anymore -- it now lives on NavRail's own
          collapse/expand toggle (shown only while the rail is collapsed),
          so the mark isn't duplicated in two places at once. */}
      <div
        data-tauri-drag-region
        className="flex h-full flex-1 items-center gap-2 px-3"
        onDoubleClick={() => void appWindow.toggleMaximize()}
      />

      <div className="flex h-full shrink-0 items-stretch">
        <button
          type="button"
          aria-label="Minimize"
          onClick={() => void appWindow.minimize()}
          className="flex h-full w-11 items-center justify-center text-sidebar-foreground/70 transition-colors duration-fast ease-standard hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
        >
          <Minus className="size-3.5" aria-hidden="true" />
        </button>
        <button
          type="button"
          aria-label={maximized ? "Restore" : "Maximize"}
          onClick={() => void appWindow.toggleMaximize()}
          className="flex h-full w-11 items-center justify-center text-sidebar-foreground/70 transition-colors duration-fast ease-standard hover:bg-sidebar-accent hover:text-sidebar-accent-foreground"
        >
          {maximized ? (
            <Copy className="size-3.5" aria-hidden="true" />
          ) : (
            <Square className="size-3" aria-hidden="true" />
          )}
        </button>
        <button
          type="button"
          aria-label="Close"
          onClick={() => void appWindow.close()}
          className="flex h-full w-11 items-center justify-center text-sidebar-foreground/70 transition-colors duration-fast ease-standard hover:bg-destructive hover:text-destructive-foreground"
        >
          <X className="size-4" aria-hidden="true" />
        </button>
      </div>
    </div>
  );
}
