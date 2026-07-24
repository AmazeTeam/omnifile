import { useState } from "react";
import { FolderPlusIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { LibrarySourceRow } from "@/features/library/components/LibrarySourceRow";
import { RemoveFolderDialog } from "@/features/library/components/RemoveFolderDialog";
import { useLibrary } from "@/features/library/hooks/use-library";
import type { LibrarySource } from "@/lib/api";
import { useBackendHealth } from "@/lib/api/use-backend-health";

/**
 * Knowledge management, not a second Search: this screen answers "what does
 * OmniFile know, and can I trust it" -- never previews document content.
 * See the Library UX & IA discovery doc for the full reasoning, including
 * why "Source" here is a frontend-only v1 concept layered over a backend
 * that only tracks a flat, permanent file index.
 */
export function LibraryPage() {
  const health = useBackendHealth();
  const { sources, addFolder, sync, removeFolder, announcement } = useLibrary();
  const [pendingRemoval, setPendingRemoval] = useState<LibrarySource | null>(null);

  const backendDown = !health.isLoading && !health.data?.reachable;

  return (
    <div className="flex h-full flex-col">
      {/* Async status changes (a source finishing or failing while the user
          is doing something else) need an explicit announcement -- unlike
          Search/Ask's synchronous UI, nothing here guarantees focus is
          anywhere near the row that just changed. */}
      <div role="status" aria-live="polite" className="sr-only">
        {announcement}
      </div>

      <div className="flex items-center justify-between border-b border-border/60 px-6 py-3">
        <h1 className="text-sm font-medium text-foreground">Library</h1>
        <Button size="sm" onClick={() => void addFolder()} disabled={backendDown}>
          <FolderPlusIcon aria-hidden="true" />
          Add folder
        </Button>
      </div>

      <div className="flex-1 overflow-y-auto p-6">
        {backendDown ? (
          <div className="flex h-full items-center justify-center">
            <ErrorState
              className="max-w-md"
              title="Backend unavailable"
              description="OmniFile can't reach its indexing backend right now. Library will resume automatically once it's back."
            />
          </div>
        ) : sources.length === 0 ? (
          <div className="flex h-full items-center justify-center">
            <EmptyState
              className="max-w-md"
              title="No folders in your library yet"
              description="Add a folder to make its documents searchable and askable."
              action={
                <Button size="sm" onClick={() => void addFolder()}>
                  <FolderPlusIcon aria-hidden="true" />
                  Add folder
                </Button>
              }
            />
          </div>
        ) : (
          <div className="rounded-lg border border-border/60">
            {sources.map((source) => (
              <div key={source.id} className="px-4">
                <LibrarySourceRow
                  source={source}
                  onSync={() => void sync(source)}
                  onRemoveRequest={() => setPendingRemoval(source)}
                />
              </div>
            ))}
          </div>
        )}
      </div>

      <RemoveFolderDialog
        source={pendingRemoval}
        onConfirm={() => pendingRemoval && void removeFolder(pendingRemoval)}
        onOpenChange={(open) => !open && setPendingRemoval(null)}
      />
    </div>
  );
}
