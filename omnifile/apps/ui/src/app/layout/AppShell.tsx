import { Outlet } from "react-router-dom";

import { CommandPalette } from "@/app/command-palette";
import { NavRail } from "@/app/layout/NavRail";
import { useInteractiveBackground } from "@/app/layout/use-interactive-background";
import { useTypography } from "@/lib/hooks/use-typography";
import { useZoom } from "@/lib/hooks/use-zoom";

/**
 * The desktop window's persistent frame: nav rail + routed content. Screens
 * mount under <Outlet/> and own everything below this line.
 */
export function AppShell() {
  // Mounted here (once, above every route) so the interface scale and its
  // Ctrl +/-/0 shortcuts apply app-wide rather than per screen.
  useZoom();
  // Same reasoning: the typeface choice must apply immediately everywhere,
  // not per screen.
  useTypography();
  const ambientRef = useInteractiveBackground<HTMLElement>();

  return (
    <div className="flex h-svh overflow-hidden bg-background text-foreground">
      <NavRail />
      {/* bg-app-ambient: the gradient wash + dot-grid texture, applied once
          here rather than per-screen (see index.css). useInteractiveBackground
          drives the cursor-reactive glow/warp on the same element via CSS
          vars. Individual screens may still layer their own accent on top
          (Home's hero). */}
      <main ref={ambientRef} className="bg-app-ambient min-w-0 flex-1 overflow-y-auto">
        <Outlet />
      </main>
      <CommandPalette />
    </div>
  );
}
