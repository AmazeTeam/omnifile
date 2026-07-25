import { AccountStatus } from "@/features/settings/components/AccountStatus";
import { CloudModeToggle } from "@/features/settings/components/CloudModeToggle";
import { DriveConnectionCard } from "@/features/settings/components/DriveConnectionCard";
import { useBackendModeStore } from "@/lib/api/backend-mode";

export function SettingsPage() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);

  return (
    <div className="mx-auto max-w-2xl space-y-8 p-6">
      <div>
        <h1 className="text-sm font-medium text-foreground">Settings</h1>
      </div>

      <section className="space-y-3">
        <h2 className="text-sm font-medium text-foreground">Cloud / Connections</h2>
        <CloudModeToggle />
        {cloudModeEnabled && (
          <>
            <AccountStatus />
            <DriveConnectionCard />
          </>
        )}
      </section>

      <section className="space-y-1 border-t border-border/60 pt-6">
        <h2 className="text-sm font-medium text-foreground">Provider / model configuration</h2>
        <p className="text-sm text-muted-foreground">
          Awaiting approved wireframes for provider/model configuration and retrieval defaults.
        </p>
      </section>
    </div>
  );
}
