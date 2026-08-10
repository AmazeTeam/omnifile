import { Link } from "react-router-dom";
import { RefreshCwIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/shared/empty-state";
import { StatusBadge } from "@/components/shared/status-badge";
import { useCloudIndex } from "@/features/library/hooks/use-cloud-index";

function formatElapsed(ms: number): string {
  const totalSeconds = Math.floor(ms / 1000);
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return minutes > 0 ? `${minutes}m ${seconds}s` : `${seconds}s`;
}

/**
 * Cloud mode's whole Library screen: no multi-source list, no folder
 * picker -- one connected Drive folder (selected in Settings), one
 * "Index" action, live status. Deliberately much simpler than desktop's
 * Source-list UI; cloud only ever has the one folder (Milestone 3 scope).
 */
export function CloudIndexPanel() {
  const {
    connection,
    status,
    startIndex,
    isStarting,
    startError,
    cancelIndex,
    isCancelling,
    cancelError,
    elapsedMs,
  } = useCloudIndex();

  if (!connection?.connected) {
    return (
      <div className="flex h-full items-center justify-center">
        <EmptyState
          className="max-w-md"
          title="No Drive folder connected"
          description="Connect a Google Drive folder in Settings before indexing."
          action={
            <Button size="sm" asChild>
              <Link to="/settings">Go to Settings</Link>
            </Button>
          }
        />
      </div>
    );
  }

  const counts = status?.counts ?? {};
  const done = counts.done ?? 0;
  const failed = counts.failed ?? 0;
  const isRunning = status?.active ?? false;
  const isComplete = !!status && status.discoveryDone && !status.active;

  return (
    <div className="flex h-full flex-col p-6">
      {/* Fair side margins on a wide window -- was edge-to-edge full width. */}
      <div className="mx-auto flex h-full w-full max-w-5xl flex-col">
        <div className="mb-4 flex items-center justify-between rounded-lg border border-border/60 px-4 py-3">
          <div>
            <p className="text-sm font-medium text-foreground">{connection.folderName}</p>
            <p className="text-sm text-muted-foreground">Connected Google Drive folder</p>
          </div>
          {isRunning ? (
            <Button
              size="sm"
              variant="outline"
              onClick={() => void cancelIndex()}
              disabled={isCancelling}
            >
              {isCancelling ? "Cancelling…" : "Cancel indexing"}
            </Button>
          ) : (
            <Button size="sm" onClick={() => void startIndex()} disabled={isStarting}>
              <RefreshCwIcon aria-hidden="true" />
              Index Drive folder
            </Button>
          )}
        </div>

        {(startError ?? cancelError) && (
          <p className="mb-4 text-sm text-destructive" role="alert">
            {startError ?? cancelError}
          </p>
        )}

        {status && (
          <div className="space-y-3 rounded-lg border border-border/60 px-4 py-3">
            <div className="flex items-center gap-2">
              {isRunning ? (
                <StatusBadge tone="brand" pulse>
                  Running
                </StatusBadge>
              ) : isComplete ? (
                <StatusBadge tone={failed > 0 ? "warning" : "success"}>
                  {failed > 0 ? "Completed with errors" : "Completed"}
                </StatusBadge>
              ) : (
                <StatusBadge tone="neutral">Idle</StatusBadge>
              )}
              {elapsedMs > 0 && (
                <span className="text-sm text-muted-foreground">{formatElapsed(elapsedMs)}</span>
              )}
            </div>

            <dl className="grid grid-cols-3 gap-4 text-sm">
              <div>
                <dt className="text-muted-foreground">Done</dt>
                <dd className="font-medium text-foreground">{done}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Failed</dt>
                <dd className="font-medium text-foreground">{failed}</dd>
              </div>
              <div>
                <dt className="text-muted-foreground">Enqueued</dt>
                <dd className="font-medium text-foreground">{status.enqueued}</dd>
              </div>
            </dl>

            {status.filesDownloaded !== undefined && (
              <p className="text-sm text-muted-foreground">
                {status.filesDownloaded} file{status.filesDownloaded === 1 ? "" : "s"} downloaded
                from Drive.
              </p>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
