import { NavLink } from "react-router-dom";
import { PanelLeftIcon } from "lucide-react";

import { AskIcon, BrandMarkIcon, LibraryIcon, SearchIcon, SettingsIcon } from "@/app/nav-icons";
import { IconButton } from "@/components/shared/icon-button";
import { StatusBadge } from "@/components/shared/status-badge";
import { Skeleton } from "@/components/ui/skeleton";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { cn } from "@/lib/utils";
import { useUIStore } from "@/state/ui-store";

const NAV_ITEMS = [
  { to: "/search", label: "Search", icon: SearchIcon },
  { to: "/ask", label: "Ask", icon: AskIcon },
  { to: "/library", label: "Library", icon: LibraryIcon },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
] as const;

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
        <div
          className={cn(
            "flex items-center gap-2 overflow-hidden text-sm font-semibold tracking-tight text-foreground",
            collapsed && "w-0 opacity-0"
          )}
        >
          <BrandMarkIcon className="size-4 shrink-0 text-primary" aria-hidden="true" />
          <span className="truncate">OmniFile</span>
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
        {NAV_ITEMS.map(({ to, label, icon: Icon }) => (
          <li key={to}>
            <NavLink
              to={to}
              className={({ isActive }) =>
                cn(
                  "relative flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-sm font-medium transition-colors",
                  "hover:bg-sidebar-accent hover:text-sidebar-accent-foreground",
                  isActive
                    ? // Background alone reads too close in weight to hover --
                      // the accent bar is what makes "selected" unambiguous.
                      "bg-sidebar-accent text-sidebar-accent-foreground before:absolute before:top-1/2 before:left-0 before:h-[18px] before:w-[3px] before:-translate-y-1/2 before:rounded-r-sm before:bg-primary before:content-['']"
                    : "text-sidebar-foreground/80"
                )
              }
            >
              <Icon className="size-4 shrink-0" aria-hidden="true" />
              <span className={cn("truncate", collapsed && "sr-only")}>{label}</span>
            </NavLink>
          </li>
        ))}
      </ul>

      {/* Status appears only when actionable -- no permanently-visible "all
          good" indicator (docs/DESIGN_PRINCIPLES.md). A healthy backend
          renders nothing here; only "unavailable" is worth a user's
          attention. Backed by the real GET /health (lib/api/real-health.ts)
          -- stopping apps/api genuinely flips this. */}
      {health.isLoading ? (
        <div
          className={cn(
            "mt-auto rounded-md border border-sidebar-border/60 bg-sidebar-accent/40 px-2.5 py-2",
            collapsed && "px-1"
          )}
        >
          <Skeleton className="h-4 w-full" />
        </div>
      ) : (
        !health.data?.reachable && (
          <div
            className={cn(
              "mt-auto rounded-md border border-sidebar-border/60 bg-sidebar-accent/40 px-2.5 py-2",
              collapsed && "px-1"
            )}
          >
            <StatusBadge tone="danger">{!collapsed && "Backend unavailable"}</StatusBadge>
          </div>
        )
      )}
    </nav>
  );
}
