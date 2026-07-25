import { useQueryClient } from "@tanstack/react-query";

import { Button } from "@/components/ui/button";
import { StatusBadge } from "@/components/shared/status-badge";
import { useBackendModeStore } from "@/lib/api/backend-mode";

/**
 * The one switch backend-mode.ts's whole resolver hangs off. Flipping it
 * invalidates every backend-derived query (health, search results, Ask
 * state, cloud account/Drive status) so nothing on screen is left showing
 * data fetched from the backend that's no longer active.
 */
export function CloudModeToggle() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const setCloudModeEnabled = useBackendModeStore((s) => s.setCloudModeEnabled);
  const queryClient = useQueryClient();

  function toggle() {
    setCloudModeEnabled(!cloudModeEnabled);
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
        <Button size="sm" variant="outline" onClick={toggle}>
          Switch to {cloudModeEnabled ? "Desktop" : "Cloud"}
        </Button>
      </div>
    </div>
  );
}
