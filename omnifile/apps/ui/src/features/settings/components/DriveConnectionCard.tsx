import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { StatusBadge } from "@/components/shared/status-badge";
import { useCloudAccount } from "@/features/settings/hooks/use-cloud-account";
import { useDriveConnection } from "@/features/settings/hooks/use-drive-connection";

/**
 * Paste-a-link folder connection (Milestone 3's revised flow -- no folder
 * picker/listing). Selecting a folder here is storage only: it does not
 * start indexing (Library's "Index Drive folder" button does that) and does
 * not touch previously indexed content until that happens.
 */
export function DriveConnectionCard() {
  const { account } = useCloudAccount();
  const { connection, isLoading, connectFolder, isConnecting, connectError } = useDriveConnection();
  const [link, setLink] = useState("");

  if (!account) return null; // nothing to connect until signed in

  async function handleConnect() {
    if (!link.trim()) return;
    try {
      await connectFolder(link.trim());
      setLink("");
    } catch {
      // connectError (from the mutation state) already renders the message.
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-border/60 px-4 py-3">
      <div className="flex items-center justify-between">
        <p className="text-sm font-medium text-foreground">Google Drive folder</p>
        {isLoading ? (
          <Skeleton className="h-5 w-24" />
        ) : connection?.connected ? (
          <StatusBadge tone="success">Connected</StatusBadge>
        ) : (
          <StatusBadge tone="neutral">Not connected</StatusBadge>
        )}
      </div>

      {connection?.connected && (
        <p className="text-sm text-muted-foreground">
          Selected folder: <span className="text-foreground">{connection.folderName}</span>
        </p>
      )}

      <div className="flex gap-2">
        <Input
          value={link}
          onChange={(e) => setLink(e.target.value)}
          placeholder="Paste a Google Drive folder link or ID"
          aria-label="Google Drive folder link or ID"
        />
        <Button
          size="sm"
          onClick={() => void handleConnect()}
          disabled={isConnecting || !link.trim()}
        >
          {isConnecting
            ? "Connecting…"
            : connection?.connected
              ? "Change folder"
              : "Connect folder"}
        </Button>
      </div>

      {connectError && <p className="text-sm text-destructive">{connectError}</p>}
    </div>
  );
}
