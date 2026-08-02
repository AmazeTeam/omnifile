import { NavLink } from "react-router-dom";
import { HelpCircleIcon, PanelLeftIcon, type LucideIcon } from "lucide-react";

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

const navLinkClassName = ({ isActive }: { isActive: boolean }) =>
  cn(
    "relative flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm font-medium transition-colors",
    "hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
    isActive
      ? // Background alone reads too close in weight to hover -- the accent
        // bar is what makes "selected" unambiguous.
        "bg-sidebar-accent text-sidebar-accent-foreground before:absolute before:top-1/2 before:left-0 before:h-[18px] before:w-[3px] before:-translate-y-1/2 before:rounded-r-sm before:bg-primary before:content-['']"
      : "text-sidebar-foreground/80"
  );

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
        "flex h-full flex-col gap-4 border-r border-sidebar-border bg-sidebar p-3 text-sidebar-foreground transition-[width] duration-base ease-standard",
        collapsed ? "w-[68px]" : "w-56"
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

      <ul className="flex flex-col gap-1">
        {PRIMARY_NAV_ITEMS.map(({ to, label, icon: Icon }) => (
          <li key={to}>
            <NavLink to={to} className={navLinkClassName}>
              <Icon className="size-4 shrink-0" aria-hidden="true" />
              <span className={cn("truncate", collapsed && "sr-only")}>{label}</span>
            </NavLink>
          </li>
        ))}
      </ul>

      {/* Settings/Help pushed to the bottom, above the health indicator and
          branding footer -- primary destinations (what you do) stay
          together at the top, secondary ones (configuration, help) read as
          a distinct, lower-priority group. */}
      <div className="mt-auto flex flex-col gap-3">
        <ul className="flex flex-col gap-1 border-t border-sidebar-border pt-3">
          <li>
            <NavLink to="/settings" className={navLinkClassName}>
              <SettingsIcon className="size-4 shrink-0" aria-hidden="true" />
              <span className={cn("truncate", collapsed && "sr-only")}>Settings</span>
            </NavLink>
          </li>
          <li>
            {/* Static, not a link: there is no help/support destination in
                the app today. Present for the sidebar's visual structure,
                deliberately not styled as interactive (no hover state) so
                it doesn't imply functionality that isn't there yet. */}
            <div className="flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm font-medium text-sidebar-foreground/50">
              <HelpCircleIcon className="size-4 shrink-0" aria-hidden="true" />
              <span className={cn("truncate", collapsed && "sr-only")}>Help &amp; Support</span>
            </div>
          </li>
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
              "rounded-md border border-sidebar-border/60 bg-sidebar-accent/40 px-2.5 py-2",
              collapsed && "px-1"
            )}
          >
            <Skeleton className="h-4 w-full" />
          </div>
        ) : (
          !health.data?.reachable && (
            <div
              className={cn(
                "rounded-md border border-sidebar-border/60 bg-sidebar-accent/40 px-2.5 py-2",
                collapsed && "px-1"
              )}
            >
              <StatusBadge tone="danger">{!collapsed && "Backend unavailable"}</StatusBadge>
            </div>
          )
        )}

        {!collapsed && (
          <div className="border-t border-sidebar-border px-1 pt-3 text-xs">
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
