import { create } from "zustand";
import { persist } from "zustand/middleware";

/**
 * Client-only UI state shared across features: things no server response
 * ever produces (nav collapse, command palette visibility). Anything that
 * comes from -- or is derived from -- the backend belongs in TanStack Query,
 * not here. See lib/api/README.md.
 */
interface UIState {
  navCollapsed: boolean;
  toggleNav: () => void;

  commandPaletteOpen: boolean;
  setCommandPaletteOpen: (open: boolean) => void;
}

export const useUIStore = create<UIState>()(
  persist(
    (set) => ({
      navCollapsed: false,
      toggleNav: () => set((s) => ({ navCollapsed: !s.navCollapsed })),

      commandPaletteOpen: false,
      setCommandPaletteOpen: (open) => set({ commandPaletteOpen: open }),
    }),
    {
      name: "omnifile-ui-state",
      // Only the durable preference is worth persisting across launches;
      // transient UI (palette open/closed) should always start closed.
      partialize: (state) => ({ navCollapsed: state.navCollapsed }),
    }
  )
);
