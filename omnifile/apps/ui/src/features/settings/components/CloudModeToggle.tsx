import { useQueryClient } from "@tanstack/react-query";

import { StatusBadge } from "@/components/shared/status-badge";
import { Switch } from "@/components/ui/switch";
import { useBackendModeStore } from "@/lib/api/backend-mode";

/**
 * The one switch backend-mode.ts's whole resolver hangs off. Flipping it
 * invalidates every backend-derived query (health, search results, Ask
 * state, cloud account/Drive status) so nothing on screen is left showing
 * data fetched from the backend that's no longer active.
 *
 * A `Switch`, not a "Switch to X" button -- this is a binary mode setting
 * (same shape as Typography's Sans/Serif switch above it), and a toggle
 * communicates "this is a persistent state," not a one-off action.
 */
export function CloudModeToggle() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const setCloudModeEnabled = useBackendModeStore((s) => s.setCloudModeEnabled);
  const queryClient = useQueryClient();

  function toggle(checked: boolean) {
    setCloudModeEnabled(checked);
    void queryClient.invalidateQueries();
  }

  return (
    <div className="flex items-center justify-between rounded-lg border border-border/60 px-4 py-3">
      <div>
        <p className="text-sm font-medium text-foreground">Cloud mode</p>
        <p className="text-sm text-muted-foreground">
          {cloudModeEnabled
            ? "Using the cloud backend (Google Drive)."
            : "Using the desktop backend (local folders)."}
        </p>
      </div>
      <div className="flex items-center gap-3">
        <StatusBadge tone={cloudModeEnabled ? "brand" : "neutral"}>
          {cloudModeEnabled ? "Cloud" : "Desktop"}
        </StatusBadge>
        <Switch checked={cloudModeEnabled} onCheckedChange={toggle} aria-label="Toggle cloud mode" />
      </div>
    </div>
  );
}
