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
import omnifileLogo from "@/assets/branding/omnifile-logo-horizontal.png";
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
          "relative flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors duration-fast ease-standard",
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
  const health = useBackendHealth();

  return (
    <nav
      aria-label="Primary"
      className={cn(
        // Solid, not frosted -- frost is reserved for overlays (dialogs,
        // command palette, context menus), never permanent structural
        // surfaces. See docs/DESIGN_PRINCIPLES.md, "Frost distribution".
        // Not part of the new ambient background wash either -- that lives
        // on <main>, this stays a plain structural surface.
        "flex h-full flex-col gap-5 border-r border-sidebar-border bg-sidebar p-4 text-sidebar-foreground transition-[width] duration-base ease-standard",
        collapsed ? "w-[68px]" : "w-64"
      )}
    >
      <div className="flex items-center justify-between px-1">
        <div className={cn("flex items-center overflow-hidden", collapsed && "w-0 opacity-0")}>
          <img src={omnifileLogo} alt="OmniFile" className="h-6 w-auto shrink-0" />
        </div>
        <IconButton
          label={collapsed ? "Expand navigation" : "Collapse navigation"}
          size="icon-sm"
          onClick={toggleNav}
        >
          <PanelLeftIcon aria-hidden="true" />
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
        <ul className="flex flex-col gap-1.5 border-t border-sidebar-border pt-4">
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
    </nav>
  );
}
