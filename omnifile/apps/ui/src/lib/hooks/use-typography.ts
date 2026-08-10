import { useEffect } from "react";

import { useUIStore } from "@/state/ui-store";

/**
 * Applies the persisted global typeface preference to the document root as
 * `data-typography`, which index.css's `--font-body` override reads. Same
 * shape as use-zoom.ts: one effect, mounted once in AppShell, so the choice
 * applies immediately everywhere and survives a restart via the store's own
 * persist middleware -- this hook only ever mirrors state onto the DOM, it
 * never owns it.
 */
export function useTypography(): void {
  const typography = useUIStore((s) => s.typography);

  useEffect(() => {
    document.documentElement.dataset.typography = typography;
  }, [typography]);
}
