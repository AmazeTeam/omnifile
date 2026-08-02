import { Outlet } from "react-router-dom";

import { CommandPalette } from "@/app/command-palette";
import { NavRail } from "@/app/layout/NavRail";
import { useZoom } from "@/lib/hooks/use-zoom";

/**
 * The desktop window's persistent frame: nav rail + routed content. Screens
 * mount under <Outlet/> and own everything below this line.
 */
export function AppShell() {
  // Mounted here (once, above every route) so the interface scale and its
  // Ctrl +/-/0 shortcuts apply app-wide rather than per screen.
  useZoom();

  return (
    <div className="flex h-svh overflow-hidden bg-background text-foreground">
      <NavRail />
      <main className="min-w-0 flex-1 overflow-y-auto">
        <Outlet />
      </main>
      <CommandPalette />
    </div>
  );
}
