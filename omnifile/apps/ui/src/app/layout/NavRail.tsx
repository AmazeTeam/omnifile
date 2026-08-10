import { useCallback, useEffect, useRef, useState } from "react";
import { NavLink } from "react-router-dom";
import { PanelLeftIcon, type LucideIcon } from "lucide-react";
import { motion } from "motion/react";

import {
  AskIcon,
  BenchmarkIcon,
  HomeNavIcon,
  LibraryIcon,
  SearchIcon,
  SettingsIcon,
} from "@/app/nav-icons";
import { iconMark } from "@/assets/branding";
import { IconButton } from "@/components/shared/icon-button";
import { StatusBadge } from "@/components/shared/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { BENCHMARK_ENABLED } from "@/lib/benchmark";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { DURATION_BASE, EASE_STANDARD, fadeInUp, staggerContainer } from "@/lib/motion";
import { cn } from "@/lib/utils";
import { useUIStore } from "@/state/ui-store";

type NavItem = { to: string; label: string; icon: LucideIcon };

const PRIMARY_NAV_ITEMS: NavItem[] = [
  { to: "/home", label: "Home", icon: HomeNavIcon },
  { to: "/search", label: "Search", icon: SearchIcon },
  { to: "/ask", label: "Ask", icon: AskIcon },
  { to: "/library", label: "Library", icon: LibraryIcon },
  // Test mode only (VITE_ENABLE_BENCHMARK) -- hidden from a normal build.
  ...(BENCHMARK_ENABLED
    ? [{ to: "/benchmark", label: "Benchmark", icon: BenchmarkIcon }]
    : []),
];

/**
 * One shared `layoutId` rendered inside whichever NavLink is currently
 * active -- motion animates it sliding between positions across renders
 * (including across the two separate <ul>s, primary nav and Settings) for
 * free, no manual position math. Replaces the old static 3px left accent
 * bar with a Linear-style filled pill that visibly moves to the new
 * selection instead of just appearing there.
 */
function ActivePill() {
  return (
    <motion.span
      layoutId="nav-active-pill"
      className="absolute inset-0 rounded-lg bg-primary/10"
      transition={{ duration: DURATION_BASE, ease: EASE_STANDARD }}
    />
  );
}

function NavItemLink({ to, label, icon: Icon, collapsed }: NavItem & { collapsed: boolean }) {
  return (
    <NavLink
      to={to}
      className={({ isActive }) =>
        cn(
          "relative flex items-center rounded-lg py-2.5 text-sm font-medium transition-colors duration-fast ease-standard",
          // Collapsed: no label in flow (sr-only pulls it out), so the icon
          // must be centered in the item's own width rather than sitting at
          // a left-biased gap/padding meant for the icon+label pair.
          collapsed ? "justify-center px-0" : "gap-3 px-3",
          "hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
          isActive ? "text-primary" : "text-sidebar-foreground/80"
        )
      }
    >
      {({ isActive }) => (
        <>
          {isActive && <ActivePill />}
          <Icon className="relative size-[18px] shrink-0" aria-hidden="true" />
          <span className={cn("relative truncate", collapsed && "sr-only")}>{label}</span>
        </>
      )}
    </NavLink>
  );
}

export function NavRail() {
  const collapsed = useUIStore((s) => s.navCollapsed);
  const toggleNav = useUIStore((s) => s.toggleNav);
  const navWidth = useUIStore((s) => s.navWidth);
  const setNavWidth = useUIStore((s) => s.setNavWidth);
  const health = useBackendHealth();
  const navRef = useRef<HTMLElement>(null);
  const [resizing, setResizing] = useState(false);

  // Drag-to-resize from the right edge, expanded state only -- collapsing
  // is a distinct mode (a fixed w-16), not "resize to the minimum," so the
  // handle plays no role there. clientX doubles as the desired width
  // directly: the rail is flush against the window's left edge, so its
  // right-edge x-coordinate *is* its width.
  const handlePointerDown = useCallback(
    (event: React.PointerEvent) => {
      if (collapsed) return;
      event.preventDefault();
      setResizing(true);

      function onPointerMove(e: PointerEvent) {
        setNavWidth(e.clientX);
      }
      function onPointerUp() {
        setResizing(false);
        window.removeEventListener("pointermove", onPointerMove);
        window.removeEventListener("pointerup", onPointerUp);
      }
      window.addEventListener("pointermove", onPointerMove);
      window.addEventListener("pointerup", onPointerUp);
    },
    [collapsed, setNavWidth]
  );

  // Cleanup safety net -- if the component unmounted mid-drag for any
  // reason, don't leave window-level listeners attached.
  useEffect(() => () => setResizing(false), []);

  // Ctrl/Cmd+\ toggles the rail from anywhere -- matches VS Code's own
  // sidebar-toggle shortcut, which is where the choice of key comes from.
  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      if (!(event.ctrlKey || event.metaKey)) return;
      if (event.key !== "\\" && event.code !== "Backslash") return;
      event.preventDefault();
      toggleNav();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [toggleNav]);

  return (
    <nav
      ref={navRef}
      aria-label="Primary"
      style={collapsed ? undefined : { width: navWidth }}
      className={cn(
        // Solid, not frosted -- frost is reserved for overlays (dialogs,
        // command palette, context menus), never permanent structural
        // surfaces. See docs/DESIGN_PRINCIPLES.md, "Frost distribution".
        // Not part of the new ambient background wash either -- that lives
        // on <main>, this stays a plain structural surface.
        "relative flex h-full flex-col gap-5 border-r border-sidebar-border bg-sidebar p-4 text-sidebar-foreground",
        // Suspended while actively dragging -- animating toward a target
        // that's changing every pointermove reads as laggy/rubber-banding,
        // not smooth. Only the discrete collapse/expand toggle wants the
        // transition.
        !resizing && "transition-[width] duration-base ease-standard",
        collapsed && "w-16"
      )}
    >
      <div
        className={cn(
          "flex items-center",
          // -mx-4 cancels the rail's own p-4 for just this row when
          // collapsed, so the enlarged brand mark below has the full 64px
          // rail width to sit in rather than the 32px inset every other
          // collapsed icon uses -- it's the one element meant to dominate.
          collapsed ? "-mx-4 justify-center" : "justify-between px-1"
        )}
      >
        {!collapsed && (
          <div className="flex items-center overflow-hidden">
            <span className="text-lg font-bold tracking-tight whitespace-nowrap">
              <span className="text-primary">Omni</span>
              <span className="text-accent">File</span>
            </span>
          </div>
        )}
        <IconButton
          label={collapsed ? "Expand navigation" : "Collapse navigation"}
          size="icon-sm"
          tooltip={false}
          onClick={toggleNav}
          className={collapsed ? "size-11" : undefined}
        >
          {/* Collapsed: the brand mark itself is the expand button (also
              replaces the icon that used to sit in the window's top-left
              corner -- one mark, one place, instead of two copies). Sized to
              at least half the rail's own width (36px of 64px) so it reads
              as the app's mark, not just another toolbar icon. Nudges up on
              hover (group-hover/button -- the "/button" group is Button's
              own, applied to every Button/IconButton) so it reads as
              clickable the way a plain icon glyph wouldn't need to. Expanded:
              back to the plain collapse chevron next to the wordmark, same
              as before. */}
          {collapsed ? (
            <img
              src={iconMark}
              alt=""
              aria-hidden="true"
              className="size-9 transition-transform duration-fast ease-standard group-hover/button:scale-110"
            />
          ) : (
            <PanelLeftIcon aria-hidden="true" />
          )}
        </IconButton>
      </div>

      {/* Stagger fires once, on mount -- the rail doesn't remount on
          navigation, so this isn't replayed on every route change. */}
      <motion.ul
        className="flex flex-col gap-1.5"
        variants={staggerContainer}
        initial="hidden"
        animate="visible"
      >
        {PRIMARY_NAV_ITEMS.map((item) => (
          <motion.li key={item.to} variants={fadeInUp}>
            <NavItemLink {...item} collapsed={collapsed} />
          </motion.li>
        ))}
      </motion.ul>

      {/* Settings/Help pushed to the bottom, above the health indicator and
          branding footer -- primary destinations (what you do) stay
          together at the top, secondary ones (configuration, help) read as
          a distinct, lower-priority group. */}
      <div className="mt-auto flex flex-col gap-4">
        <ul className="flex flex-col gap-1.5">
          <li>
            <NavItemLink to="/settings" label="Settings" icon={SettingsIcon} collapsed={collapsed} />
          </li>
          {/* A "Help & Support" row used to sit here with no destination. Its
              dimmed styling read as "disabled right now" rather than "does not
              exist", which is a different and misleading promise next to five
              working links. Removed until there is something real to point at
              -- an item that does nothing costs more trust than a missing one. */}
        </ul>

        {/* Status appears only when actionable -- no permanently-visible
            "all good" indicator (docs/DESIGN_PRINCIPLES.md). A healthy
            backend renders nothing here; only "unavailable" is worth a
            user's attention. Backed by the real GET /health
            (lib/api/real-health.ts) -- stopping apps/api genuinely flips
            this. */}
        {health.isLoading ? (
          <div
            className={cn(
              "rounded-lg border border-sidebar-border/60 bg-sidebar-accent/40 px-3 py-2",
              collapsed && "px-1"
            )}
          >
            <Skeleton className="h-4 w-full" />
          </div>
        ) : (
          !health.data?.reachable && (
            <div
              className={cn(
                "rounded-lg border border-sidebar-border/60 bg-sidebar-accent/40 px-3 py-2",
                collapsed && "px-1"
              )}
            >
              <StatusBadge tone="danger">{!collapsed && "Backend unavailable"}</StatusBadge>
            </div>
          )
        )}

        {/* Spacing alone separates this from the list above -- fewer
            borders, per the visual-overhaul pass (was border-t + pt-3). */}
        {!collapsed && (
          <div className="px-1 text-xs">
            <div className="font-semibold text-sidebar-foreground">OmniFile</div>
            <div className="text-sidebar-foreground/60">
              Your knowledge, <span className="text-primary">one question away.</span>
            </div>
          </div>
        )}
      </div>

      {!collapsed && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize navigation"
          onPointerDown={handlePointerDown}
          className={cn(
            "absolute top-0 right-0 h-full w-1 shrink-0 cursor-col-resize touch-none",
            "hover:bg-ring/50",
            resizing && "bg-ring/50"
          )}
        />
      )}
    </nav>
  );
}
