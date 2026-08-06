import { useState } from "react";
import { FolderPlusIcon, SparklesIcon, Undo2Icon } from "lucide-react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { ApplyOrganizationDialog } from "@/features/library/components/ApplyOrganizationDialog";
import { CloudIndexPanel } from "@/features/library/components/CloudIndexPanel";
import { IndexingControlPanel } from "@/features/library/components/IndexingControlPanel";
import { LibrarySourceRow } from "@/features/library/components/LibrarySourceRow";
import { OrganizationTree } from "@/features/library/components/OrganizationTree";
import { RemoveFolderDialog } from "@/features/library/components/RemoveFolderDialog";
import { useCloudIndex } from "@/features/library/hooks/use-cloud-index";
import { useCloudOrganize } from "@/features/library/hooks/use-cloud-organize";
import { useLibrary } from "@/features/library/hooks/use-library";
import type { LibrarySource } from "@/lib/api";
import { useBackendModeStore } from "@/lib/api/backend-mode";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import {
  analyzeOrganization,
  applyOrganization,
  undoOrganization,
  type OrganizeFile,
  type OrganizeFolder,
} from "@/lib/api/real-organize";
import { platform } from "@/lib/platform";
import { runPlatformAction } from "@/lib/platform-action";

function handleOpenOrganizedFile(file: OrganizeFile) {
  void runPlatformAction(() => platform.openFile({ path: file.path }), "open the file");
}

/** Shared by both modes' Organization tab -- same empty/analyzing/populated
 * states, just fed by a different data source (per-source desktop calls vs.
 * cloud's single tenant-scoped call). */
function OrganizationView({
  folders,
  analyzing,
  canAnalyze,
  onAnalyze,
}: {
  folders: OrganizeFolder[] | null;
  analyzing: boolean;
  canAnalyze: boolean;
  onAnalyze: () => void;
}) {
  if (folders === null) {
    return (
      <div className="flex h-full items-center justify-center">
        <EmptyState
          className="max-w-md"
          title="No organization analyzed yet"
          description="Cluster your library's files into an AI-proposed semantic tree. Analyzing changes nothing on disk -- you review the proposal first, then choose whether to apply it."
          action={
            <Button size="sm" onClick={onAnalyze} disabled={analyzing || !canAnalyze}>
              <SparklesIcon aria-hidden="true" />
              {analyzing ? "Analyzing…" : "Organize Library"}
            </Button>
          }
        />
      </div>
    );
  }
  if (folders.length === 0) {
    return (
      <div className="flex h-full items-center justify-center">
        <EmptyState
          className="max-w-md"
          title="No clusters proposed"
          description="The organization agent didn't find enough indexed content to group yet."
        />
      </div>
    );
  }
  return <OrganizationTree folders={folders} onOpenFile={handleOpenOrganizedFile} />;
}

/**
 * Knowledge management, not a second Search: this screen answers "what does
 * OmniFile know, and can I trust it" -- never previews document content.
 * See the Library UX & IA discovery doc for the full reasoning, including
 * why "Source" here is a frontend-only v1 concept layered over a backend
 * that only tracks a flat, permanent file index.
 *
 * Cloud mode renders a different body (no multi-source list, no folder
 * picker -- cloud only ever has the one Drive folder connected in Settings,
 * Milestone 3 scope) but keeps the same List/Organization tab structure as
 * desktop for a consistent layout, with CloudIndexPanel standing in for the
 * source list and useCloudOrganize's single tenant-scoped call standing in
 * for desktop's per-source analysis.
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
  // One plan id per analysed source -- applying is per-plan server-side,
  // since each source was analysed as its own paused agent run.
  const [planIds, setPlanIds] = useState<string[]>([]);
  const [confirmingApply, setConfirmingApply] = useState<OrganizeFolder[] | null>(null);
  const [applying, setApplying] = useState(false);
  // Set once moves have been made and there is still a journal to reverse.
  const [undoablePlanIds, setUndoablePlanIds] = useState<string[]>([]);

  const cloudIndex = useCloudIndex();
  const cloudOrganize = useCloudOrganize();
  const [cloudView, setCloudView] = useState<"list" | "organization">("list");

  async function runAnalysis() {
    setOrganizing(true);
    try {
      // One call per source; a folder name that happens to repeat across
      // sources just renders as two separate clusters -- no merge logic to
      // get wrong for a per-source concept like Library's Source.
      await runPlatformAction(async () => {
        const results = await Promise.all(sources.map((s) => analyzeOrganization(s.path)));
        setOrganizeFolders(results.flatMap((r) => r.folders));
        setPlanIds(results.map((r) => r.planId).filter((id): id is string => !!id));
        // A fresh analysis supersedes any earlier run: those plans describe a
        // layout that no longer matches what is on screen, so offering undo
        // for them would reverse something the user is no longer looking at.
        setUndoablePlanIds([]);
      }, "analyze organization");
    } finally {
      setOrganizing(false);
    }
  }

  async function confirmApply() {
    setApplying(true);
    try {
      await runPlatformAction(async () => {
        const results = await Promise.all(planIds.map((id) => applyOrganization(id)));
        const moved = results.reduce((n, r) => n + r.moved.length, 0);
        const failed = results.reduce((n, r) => n + r.failed.length, 0);

        setUndoablePlanIds(planIds.filter((_, i) => results[i]?.canUndo === true));
        setConfirmingApply(null);
        // The tree showed where files *would* go; it is now stale, and
        // re-analysing would cost another LLM call the user did not ask for.
        setOrganizeFolders(null);
        setPlanIds([]);

        if (failed > 0) {
          toast.warning(`Moved ${moved} file${moved === 1 ? "" : "s"}, ${failed} failed`, {
            description: "Files that failed to move were left where they were.",
          });
        } else {
          toast.success(`Organized ${moved} file${moved === 1 ? "" : "s"}`, {
            description: "Use Undo to put everything back.",
          });
        }
      }, "organize files");
    } finally {
      setApplying(false);
    }
  }

  async function runUndo() {
    await runPlatformAction(async () => {
      const results = await Promise.all(undoablePlanIds.map((id) => undoOrganization(id)));
      const restored = results.reduce((n, r) => n + r.moved.length, 0);
      setUndoablePlanIds([]);
      toast.success(`Restored ${restored} file${restored === 1 ? "" : "s"}`, {
        description: "Your folders are back the way they were.",
      });
    }, "undo the organization");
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
    // Analysis only makes sense once something has actually been indexed --
    // same gate CloudIndexPanel uses for its own "Completed" badge.
    const canAnalyze = !!cloudIndex.status?.discoveryDone && !cloudIndex.status?.active;

    return (
      <div className="flex h-full flex-col">
        <div className="flex items-center justify-between border-b border-border/60 px-6 py-3">
          <div className="flex items-center gap-4">
            <h1 className="text-sm font-medium text-foreground">Library</h1>
            <Tabs
              value={cloudView}
              onValueChange={(v) => setCloudView(v as "list" | "organization")}
            >
              <TabsList>
                <TabsTrigger value="list">List</TabsTrigger>
                <TabsTrigger value="organization">Organization</TabsTrigger>
              </TabsList>
            </Tabs>
          </div>
          {cloudView === "organization" && (
            <Button
              size="sm"
              variant="outline"
              onClick={() => void cloudOrganize.runAnalysis()}
              disabled={backendDown || cloudOrganize.analyzing || !canAnalyze}
            >
              <SparklesIcon aria-hidden="true" />
              {cloudOrganize.analyzing ? "Analyzing…" : "Organize Library"}
            </Button>
          )}
        </div>
        {backendDown ? (
          <div className="flex flex-1 items-center justify-center">
            <ErrorState
              className="max-w-md"
              title="Backend unavailable"
              description="OmniFile can't reach the cloud backend right now. Library will resume automatically once it's back."
            />
          </div>
        ) : cloudView === "organization" ? (
          <div className="flex-1 overflow-y-auto p-6">
            <OrganizationView
              folders={cloudOrganize.folders}
              analyzing={cloudOrganize.analyzing}
              canAnalyze={canAnalyze}
              onAnalyze={() => void cloudOrganize.runAnalysis()}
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
            <>
              {undoablePlanIds.length > 0 && (
                <Button
                  size="sm"
                  variant="outline"
                  onClick={() => void runUndo()}
                  disabled={backendDown}
                >
                  <Undo2Icon aria-hidden="true" />
                  Undo
                </Button>
              )}
              <Button
                size="sm"
                variant="outline"
                onClick={() => void runAnalysis()}
                disabled={backendDown || organizing || sources.length === 0}
              >
                <SparklesIcon aria-hidden="true" />
                {organizing ? "Analyzing…" : "Organize Library"}
              </Button>
              {/* Only offered once there is a plan to apply -- and the plan
                  ids are what make it possible, so an analysis that returned
                  none (cloud, or an older API) simply stays read-only. */}
              {organizeFolders !== null &&
                organizeFolders.length > 0 &&
                planIds.length > 0 && (
                  <Button
                    size="sm"
                    onClick={() => setConfirmingApply(organizeFolders)}
                    disabled={backendDown || organizing}
                  >
                    Apply
                  </Button>
                )}
            </>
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
          <OrganizationView
            folders={organizeFolders}
            analyzing={organizing}
            canAnalyze={true}
            onAnalyze={() => void runAnalysis()}
          />
        ) : (
          <div className="flex flex-col gap-4">
            {/* Engine-wide, so it sits above the list rather than on a row:
                there is one pipeline, and pausing pauses all of it. */}
            <IndexingControlPanel />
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
          </div>
        )}
      </div>

      <RemoveFolderDialog
        source={pendingRemoval}
        pending={removing}
        onConfirm={() => void confirmRemoval()}
        onOpenChange={(open) => !open && setPendingRemoval(null)}
      />

      <ApplyOrganizationDialog
        folders={confirmingApply}
        pending={applying}
        onConfirm={() => void confirmApply()}
        onOpenChange={(open) => !open && setConfirmingApply(null)}
      />
    </div>
  );
}
