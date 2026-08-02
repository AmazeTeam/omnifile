import { useEffect } from "react";

import { useUIStore } from "@/state/ui-store";

/** The rem basis every Tailwind size resolves against (see index.css). */
const BASE_FONT_SIZE_PX = 16;

/**
 * Applies the persisted interface scale and binds the standard desktop zoom
 * shortcuts (Ctrl/Cmd +, -, 0).
 *
 * Implemented by scaling the ROOT font size rather than the CSS `zoom`
 * property or Tauri's webview zoom. Tailwind sizes and spacing are all
 * rem-based, so this scales type, padding, and controls together -- while
 * viewport units keep resolving against the real window. `zoom` would scale
 * `h-svh` too, making the shell taller than the window and adding an outer
 * scrollbar at any level above 100%.
 *
 * Mounted once, in AppShell.
 */
export function useZoom(): void {
  const zoom = useUIStore((s) => s.zoom);
  const zoomIn = useUIStore((s) => s.zoomIn);
  const zoomOut = useUIStore((s) => s.zoomOut);
  const resetZoom = useUIStore((s) => s.resetZoom);

  useEffect(() => {
    const root = document.documentElement;
    root.style.fontSize = `${BASE_FONT_SIZE_PX * zoom}px`;
    return () => {
      root.style.fontSize = "";
    };
  }, [zoom]);

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (!event.ctrlKey && !event.metaKey) return;

      switch (event.key) {
        // "+" needs both spellings: the main-row key reports "=" unshifted and
        // "+" shifted, while the numpad reports "Add". Matching only "+" makes
        // Ctrl+= (what most people actually press) do nothing.
        case "+":
        case "=":
        case "Add":
          event.preventDefault();
          zoomIn();
          break;
        case "-":
        case "_":
        case "Subtract":
          event.preventDefault();
          zoomOut();
          break;
        case "0":
          event.preventDefault();
          resetZoom();
          break;
        default:
          break;
      }
    }

    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [zoomIn, zoomOut, resetZoom]);
}
