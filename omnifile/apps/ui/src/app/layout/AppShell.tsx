import { Outlet } from "react-router-dom";

import { CommandPalette } from "@/app/command-palette";
import { NavRail } from "@/app/layout/NavRail";
import { TitleBar } from "@/app/layout/TitleBar";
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
    <div className="flex h-svh flex-col overflow-hidden bg-background text-foreground">
      <TitleBar />
      <div className="flex min-h-0 flex-1">
        <NavRail />
        {/* bg-app-ambient: the gradient wash, applied once here rather than
            per-screen (see index.css). useInteractiveBackground drives the
            cursor-reactive glow/warp on this element via CSS vars, which
            .bg-dot-grid/.bg-dot-grid-glow below read by inheritance.
            `relative isolate` + `overflow-hidden` on <main> itself (not
            overflow-y-auto) is deliberate: the dot-grid layers are direct,
            non-scrolling children positioned against <main>'s own box, so
            they stay pinned behind every screen's content regardless of
            scroll position -- only the inner div actually scrolls. */}
        <main
          ref={ambientRef}
          className="bg-app-ambient relative isolate min-w-0 flex-1 overflow-hidden"
        >
          {/* -z-10: an absolutely-positioned element paints above normal-flow
              siblings by default regardless of source order, so without an
              explicit negative z-index these would sit on top of every
              screen's actual content (cards, the Ask composer, everything)
              instead of behind it. `isolate` above keeps this scoped to
              behind *this* <main>'s own content, not the window's root
              stacking context. */}
          <div
            aria-hidden="true"
            className="bg-dot-grid pointer-events-none absolute inset-0 -z-10"
          />
          <div
            aria-hidden="true"
            className="bg-dot-grid-glow pointer-events-none absolute inset-0 -z-10"
          />
          <div className="h-full w-full overflow-y-auto">
            <Outlet />
          </div>
        </main>
        <CommandPalette />
      </div>
    </div>
  );
}
