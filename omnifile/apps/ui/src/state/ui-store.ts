import { create } from "zustand";
import { persist } from "zustand/middleware";

/**
 * Client-only UI state shared across features: things no server response
 * ever produces (nav collapse, command palette visibility). Anything that
 * comes from -- or is derived from -- the backend belongs in TanStack Query,
 * not here. See lib/api/README.md.
 */
/**
 * Discrete zoom steps rather than a free-running multiplier: Ctrl +/- should
 * land on predictable, legible sizes (the same reason browsers use a fixed
 * ladder) and every step stays on a clean half-pixel at a 16px base.
 */
export const ZOOM_LEVELS = [0.75, 0.85, 1, 1.15, 1.3, 1.5] as const;
export const DEFAULT_ZOOM = 1;

function stepZoom(current: number, direction: 1 | -1): number {
  // Nearest defined step, so a persisted value from an older ladder still
  // moves sensibly instead of getting stuck.
  const index = ZOOM_LEVELS.reduce(
    (best, level, i) =>
      Math.abs(level - current) < Math.abs(ZOOM_LEVELS[best] - current) ? i : best,
    0
  );
  const next = Math.min(ZOOM_LEVELS.length - 1, Math.max(0, index + direction));
  return ZOOM_LEVELS[next];
}

interface UIState {
  navCollapsed: boolean;
  toggleNav: () => void;

  commandPaletteOpen: boolean;
  setCommandPaletteOpen: (open: boolean) => void;

  /** Interface scale. Applied to the document root by use-zoom.ts. */
  zoom: number;
  setZoom: (zoom: number) => void;
  zoomIn: () => void;
  zoomOut: () => void;
  resetZoom: () => void;

  /** Global body typeface. Applied to the document root by use-typography.ts.
   * Independent of light/dark theme -- a reading-style preference, not a
   * color-scheme one. Display headings (data-heading="display") stay serif
   * regardless of this setting; see index.css. */
  typography: "sans" | "serif";
  setTypography: (typography: "sans" | "serif") => void;
}

export const useUIStore = create<UIState>()(
  persist(
    (set) => ({
      navCollapsed: false,
      toggleNav: () => set((s) => ({ navCollapsed: !s.navCollapsed })),

      commandPaletteOpen: false,
      setCommandPaletteOpen: (open) => set({ commandPaletteOpen: open }),

      zoom: DEFAULT_ZOOM,
      setZoom: (zoom) =>
        set({
          zoom: Math.min(ZOOM_LEVELS[ZOOM_LEVELS.length - 1], Math.max(ZOOM_LEVELS[0], zoom)),
        }),
      zoomIn: () => set((s) => ({ zoom: stepZoom(s.zoom, 1) })),
      zoomOut: () => set((s) => ({ zoom: stepZoom(s.zoom, -1) })),
      resetZoom: () => set({ zoom: DEFAULT_ZOOM }),

      typography: "sans",
      setTypography: (typography) => set({ typography }),
    }),
    {
      name: "omnifile-ui-state",
      // Only durable preferences are persisted across launches; transient UI
      // (palette open/closed) should always start closed.
      partialize: (state) => ({
        navCollapsed: state.navCollapsed,
        zoom: state.zoom,
        typography: state.typography,
      }),
    }
  )
);
