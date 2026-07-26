import { useState } from "react";
import { FolderPlusIcon, SparklesIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { CloudIndexPanel } from "@/features/library/components/CloudIndexPanel";
import { LibrarySourceRow } from "@/features/library/components/LibrarySourceRow";
import { OrganizationTree } from "@/features/library/components/OrganizationTree";
import { RemoveFolderDialog } from "@/features/library/components/RemoveFolderDialog";
import { useLibrary } from "@/features/library/hooks/use-library";
import type { LibrarySource } from "@/lib/api";
import { useBackendModeStore } from "@/lib/api/backend-mode";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import {
  analyzeOrganization,
  type OrganizeFile,
  type OrganizeFolder,
} from "@/lib/api/real-organize";
import { platform } from "@/lib/platform";
import { runPlatformAction } from "@/lib/platform-action";

/**
 * Knowledge management, not a second Search: this screen answers "what does
 * OmniFile know, and can I trust it" -- never previews document content.
 * See the Library UX & IA discovery doc for the full reasoning, including
 * why "Source" here is a frontend-only v1 concept layered over a backend
 * that only tracks a flat, permanent file index.
 *
 * Cloud mode renders a completely different body (CloudIndexPanel): no
 * multi-source list, no folder picker -- cloud only ever has the one Drive
 * folder connected in Settings (Milestone 3 scope). Desktop's Source-list
 * flow below is otherwise unchanged.
 */
export function LibraryPage() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const health = useBackendHealth();
  const { sources, addFolder, sync, removeFolder, announcement } = useLibrary();
  const [pendingRemoval, setPendingRemoval] = useState<LibrarySource | null>(null);
  // Removal blocks on in-flight VLM calls returning, so it can take tens of
  // seconds -- the dialog stays open and busy rather than closing instantly.
  const [removing, setRemoving] = useState(false);

  // Organization view: read-only AI clustering (analyzeOrganization ->
  // Plan.scheme, moves nothing -- see real-organize.ts). Session-only state,
  // not persisted like sources: re-analyze after adding/removing folders
  // rather than showing a stale tree.
  const [view, setView] = useState<"list" | "organization">("list");
  const [organizeFolders, setOrganizeFolders] = useState<OrganizeFolder[] | null>(null);
  const [organizing, setOrganizing] = useState(false);

  async function runAnalysis() {
    setOrganizing(true);
    try {
      // One call per source; a folder name that happens to repeat across
      // sources just renders as two separate clusters -- no merge logic to
      // get wrong for a per-source concept like Library's Source.
      await runPlatformAction(async () => {
        const results = await Promise.all(sources.map((s) => analyzeOrganization(s.path)));
        setOrganizeFolders(results.flatMap((r) => r.folders));
      }, "analyze organization");
    } finally {
      setOrganizing(false);
    }
  }

  function handleOpenOrganizedFile(file: OrganizeFile) {
    void runPlatformAction(() => platform.openFile({ path: file.path }), "open the file");
  }

  async function confirmRemoval() {
    if (!pendingRemoval) return;
    setRemoving(true);
    try {
      // Keep the dialog open on failure so the error is attached to a
      // retryable action, not just a toast over an empty screen.
      if (await removeFolder(pendingRemoval)) setPendingRemoval(null);
    } finally {
      setRemoving(false);
    }
  }

  const backendDown = !health.isLoading && !health.data?.reachable;

  if (cloudModeEnabled) {
    return (
      <div className="flex h-full flex-col">
        <div className="flex items-center justify-between border-b border-border/60 px-6 py-3">
          <h1 className="text-sm font-medium text-foreground">Library</h1>
        </div>
        {backendDown ? (
          <div className="flex flex-1 items-center justify-center">
            <ErrorState
              className="max-w-md"
              title="Backend unavailable"
              description="OmniFile can't reach the cloud backend right now. Library will resume automatically once it's back."
            />
          </div>
        ) : (
          <CloudIndexPanel />
        )}
      </div>
    );
  }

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
        <div className="flex items-center gap-4">
          <h1 className="text-sm font-medium text-foreground">Library</h1>
          <Tabs value={view} onValueChange={(v) => setView(v as "list" | "organization")}>
            <TabsList>
              <TabsTrigger value="list">List</TabsTrigger>
              <TabsTrigger value="organization">Organization</TabsTrigger>
            </TabsList>
          </Tabs>
        </div>
        <div className="flex items-center gap-2">
          {view === "organization" && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => void runAnalysis()}
              disabled={backendDown || organizing || sources.length === 0}
            >
              <SparklesIcon aria-hidden="true" />
              {organizing ? "Analyzing…" : "Analyze Organization"}
            </Button>
          )}
          <Button size="sm" onClick={() => void addFolder()} disabled={backendDown}>
            <FolderPlusIcon aria-hidden="true" />
            Add folder
          </Button>
        </div>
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
        ) : view === "organization" ? (
          organizeFolders === null ? (
            <div className="flex h-full items-center justify-center">
              <EmptyState
                className="max-w-md"
                title="No organization analyzed yet"
                description="Cluster your library's files into an AI-proposed semantic tree. Nothing on disk changes -- this is a view, not a reorganization."
                action={
                  <Button size="sm" onClick={() => void runAnalysis()} disabled={organizing}>
                    <SparklesIcon aria-hidden="true" />
                    {organizing ? "Analyzing…" : "Analyze Organization"}
                  </Button>
                }
              />
            </div>
          ) : organizeFolders.length === 0 ? (
            <div className="flex h-full items-center justify-center">
              <EmptyState
                className="max-w-md"
                title="No clusters proposed"
                description="The organization agent didn't find enough indexed content to group yet."
              />
            </div>
          ) : (
            <OrganizationTree folders={organizeFolders} onOpenFile={handleOpenOrganizedFile} />
          )
        ) : (
          <div className="rounded-lg border border-border/60">
            {sources.map((source) => (
              <div key={source.id} className="px-4">
                <LibrarySourceRow
                  source={source}
                  onSync={() => void sync(source)}
                  onRemoveRequest={() => setPendingRemoval(source)}
                  busy={removing && pendingRemoval?.id === source.id}
                />
              </div>
            ))}
          </div>
        )}
      </div>

      <RemoveFolderDialog
        source={pendingRemoval}
        pending={removing}
        onConfirm={() => void confirmRemoval()}
        onOpenChange={(open) => !open && setPendingRemoval(null)}
      />
    </div>
  );
}
