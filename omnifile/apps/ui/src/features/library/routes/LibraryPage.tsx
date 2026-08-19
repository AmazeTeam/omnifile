import { useState } from "react";
import { CheckIcon, FolderPlusIcon, SparklesIcon, Undo2Icon } from "lucide-react";
import { motion, useReducedMotion } from "motion/react";
import { toast } from "sonner";

import { librarianArt } from "@/assets/branding";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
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
  type OrganizeSummary,
} from "@/lib/api/real-organize";
import { platform } from "@/lib/platform";
import { runPlatformAction } from "@/lib/platform-action";
import { cn } from "@/lib/utils";

function handleOpenOrganizedFile(file: OrganizeFile) {
  void runPlatformAction(() => platform.openFile({ path: file.path }), "open the file");
}

/**
 * Purely atmospheric -- sits in the page's own margin gutter (the same space
 * the max-w-5xl content column already leaves on a wide window), so it never
 * competes with or sits under the opaque content card. First child in DOM
 * order (not a negative z-index) so it paints above the app-wide dot-grid but
 * below the page's real content, which comes after it in the tree. Hidden
 * below `lg` -- at narrower widths the content column fills the available
 * space and there's no gutter left to put it in.
 *
 * Wrapped in an `inset-0 overflow-hidden` clip layer, which is load-bearing,
 * not cosmetic: `absolute` takes the image out of normal flow, but an
 * absolutely-positioned box still contributes to its scroll container's
 * *scrollable overflow* area. Anchored at `bottom-0`, the idle wobble's
 * positive-y keyframes (and the rotation swinging the lower corners down)
 * pushed it a few pixels past the page box on every loop, which propagated
 * up to AppShell's overflow-y-auto div -- so the window's scrollbar appeared
 * and vanished on a 14s cycle with no real content to scroll to. The wrapper
 * is exactly the page box (inset-0, contributing no overflow of its own) and
 * clips the wobble instead of letting it extend the page.
 *
 * Side is picked once per mount, not fixed -- "sometimes right, sometimes
 * left" per the brief, so the corner isn't identical every single visit.
 * Same slow idle wobble as Home's logo (lib/motion.ts doesn't have a shared
 * variant for this since Home's is also one-off; duration is longer here --
 * "slowly" was explicit -- and gated behind prefers-reduced-motion the same
 * way).
 */
function LibrarianDecoration() {
  const prefersReducedMotion = useReducedMotion();
  const [side] = useState<"left" | "right">(() => (Math.random() < 0.5 ? "left" : "right"));

  return (
    <div aria-hidden="true" className="pointer-events-none absolute inset-0 overflow-hidden">
      <motion.img
        src={librarianArt}
        alt=""
        className={cn(
          "absolute bottom-0 hidden h-80 w-auto opacity-70 select-none lg:block",
          side === "right" ? "right-4" : "left-4"
        )}
        animate={
          prefersReducedMotion
            ? undefined
            : {
                x: [0, 4, -3, 5, -3, 0],
                y: [0, -5, 4, -3, 5, 0],
                rotate: [0, -3, 2, -2, 3, 0],
              }
        }
        transition={{ duration: 14, repeat: Infinity, ease: "easeInOut" }}
      />
    </div>
  );
}

/** Shared by both modes' Organization tab -- same empty/analyzing/populated
 * states, just fed by a different data source (per-source desktop calls vs.
 * cloud's single tenant-scoped call). */
/**
 * The headline counts, above the tree. Present because the tree alone answers
 * "where would things go" but not "how much of my library is this actually
 * touching" -- and for a feature that rearranges someone's documents, the
 * second question is the one worth answering before they click Apply.
 *
 * "Already filed" is deliberately shown even though it represents no action:
 * it is the number that distinguishes "we examined 400 files and 360 were
 * already correct" from "we only found 40 files".
 */
function OrganizationSummaryBar({ summary }: { summary: OrganizeSummary }) {
  const stats: Array<{ label: string; value: number; muted?: boolean }> = [
    { label: "files scanned", value: summary.filesScanned },
    { label: "folders proposed", value: summary.foldersProposed },
    { label: "files to move", value: summary.moves },
    { label: "already filed", value: summary.alreadyFiled, muted: true },
    { label: "need review", value: summary.needsReview, muted: true },
  ];
  return (
    <div className="mb-3 flex flex-wrap gap-x-6 gap-y-2 rounded-lg border border-border/60 px-4 py-3">
      {stats.map((stat) => (
        <div key={stat.label} className="flex items-baseline gap-1.5">
          <span
            className={cn(
              "text-sm font-semibold tabular-nums",
              stat.muted && stat.value === 0 && "text-muted-foreground"
            )}
          >
            {stat.value}
          </span>
          <span className="text-xs text-muted-foreground">{stat.label}</span>
        </div>
      ))}
    </div>
  );
}

function OrganizationView({
  folders,
  summary,
  analyzing,
  canAnalyze,
  onAnalyze,
}: {
  folders: OrganizeFolder[] | null;
  summary: OrganizeSummary | null;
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
  return (
    <div>
      {summary && <OrganizationSummaryBar summary={summary} />}
      <OrganizationTree folders={folders} onOpenFile={handleOpenOrganizedFile} />
    </div>
  );
}

/**
 * Desktop-only: picking *which* folders the next analysis covers. Previously
 * this was a row of checkboxes on the List tab (selection buried in a screen
 * about indexing, not organizing) and analysis always covered every source
 * regardless. Moved here, onto the Organization tab itself, as the thing you
 * see first -- cards you check, then one big button that acts on exactly
 * what's checked.
 */
function OrganizeFolderPicker({
  sources,
  selectedIds,
  onToggle,
  onOrganize,
  organizing,
}: {
  sources: LibrarySource[];
  selectedIds: Set<string>;
  onToggle: (id: string) => void;
  onOrganize: () => void;
  organizing: boolean;
}) {
  return (
    <div className="flex flex-col items-center gap-5">
      <p className="self-start text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        Select folders to organize
      </p>
      <div className="grid w-full grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {sources.map((source) => {
          const checked = selectedIds.has(source.id);
          return (
            <Card key={source.id} interactive asChild>
              {/* aria-pressed on the one real control -- the checkmark below
                  is a visual echo, not a second (invalid, nested) control. */}
              <button
                type="button"
                aria-pressed={checked}
                onClick={() => onToggle(source.id)}
                className={cn(
                  "flex w-full items-start gap-3 p-4 text-left",
                  checked && "ring-2 ring-primary/50"
                )}
              >
                <span
                  aria-hidden="true"
                  className={cn(
                    "mt-0.5 flex size-4 shrink-0 items-center justify-center rounded-[4px] border transition-colors duration-fast ease-standard",
                    checked ? "border-primary bg-primary text-primary-foreground" : "border-input"
                  )}
                >
                  {checked && <CheckIcon className="size-3" />}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate text-sm font-semibold text-foreground">
                    {source.displayName}
                  </p>
                  <p className="truncate font-mono text-[11px] text-muted-foreground">
                    {source.path}
                  </p>
                  {source.documentCount != null && (
                    <p className="mt-1 text-xs text-muted-foreground">
                      {source.documentCount} document{source.documentCount === 1 ? "" : "s"}
                    </p>
                  )}
                </div>
              </button>
            </Card>
          );
        })}
      </div>
      <Button size="lg" onClick={onOrganize} disabled={organizing || selectedIds.size === 0}>
        <SparklesIcon aria-hidden="true" />
        {organizing
          ? "Analyzing…"
          : `Organize ${selectedIds.size} folder${selectedIds.size === 1 ? "" : "s"}`}
      </Button>
    </div>
  );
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
  // null means "no manual selection made yet" -> every current source counts
  // as selected, preserving the old organize-everything default. Once the
  // user checks/unchecks a row this becomes a concrete set that Organize
  // Library reads from instead of always using the full source list.
  const [selectedSourceIds, setSelectedSourceIds] = useState<Set<string> | null>(null);
  const selectedIds = selectedSourceIds ?? new Set(sources.map((s) => s.id));
  function toggleSourceSelected(id: string) {
    setSelectedSourceIds((prev) => {
      const base = prev ?? new Set(sources.map((s) => s.id));
      const next = new Set(base);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }
  const [organizeFolders, setOrganizeFolders] = useState<OrganizeFolder[] | null>(null);
  const [organizeSummary, setOrganizeSummary] = useState<OrganizeSummary | null>(null);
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
    // Only the folders checked in the List view -- previously every source
    // was analyzed regardless of selection, with no way to organize a
    // subset of the library.
    const targets = sources.filter((s) => selectedIds.has(s.id));
    setOrganizing(true);
    try {
      // One call per source; a folder name that happens to repeat across
      // sources just renders as two separate clusters -- no merge logic to
      // get wrong for a per-source concept like Library's Source.
      await runPlatformAction(async () => {
        const results = await Promise.all(targets.map((s) => analyzeOrganization(s.path)));
        setOrganizeFolders(results.flatMap((r) => r.folders));
        // Summed across sources: each was analysed as its own run, but the
        // user selected them together and sees one tree, so one set of counts
        // is what matches what is on screen.
        setOrganizeSummary(
          results.reduce<OrganizeSummary>(
            (total, result) => ({
              filesScanned: total.filesScanned + (result.summary?.filesScanned ?? 0),
              foldersProposed: total.foldersProposed + (result.summary?.foldersProposed ?? 0),
              moves: total.moves + (result.summary?.moves ?? 0),
              highConfidence: total.highConfidence + (result.summary?.highConfidence ?? 0),
              needsReview: total.needsReview + (result.summary?.needsReview ?? 0),
              alreadyFiled: total.alreadyFiled + (result.summary?.alreadyFiled ?? 0),
              // Observability totals are summed too, so a multi-source run
              // reports what the whole analysis actually cost rather than
              // whichever source happened to be last.
              metrics: {
                llmCalls: (total.metrics?.llmCalls ?? 0) + (result.summary?.metrics?.llmCalls ?? 0),
                retries: (total.metrics?.retries ?? 0) + (result.summary?.metrics?.retries ?? 0),
                batchSplits:
                  (total.metrics?.batchSplits ?? 0) + (result.summary?.metrics?.batchSplits ?? 0),
                failedBatches:
                  (total.metrics?.failedBatches ?? 0) +
                  (result.summary?.metrics?.failedBatches ?? 0),
                promptTokens:
                  (total.metrics?.promptTokens ?? 0) + (result.summary?.metrics?.promptTokens ?? 0),
                completionTokens:
                  (total.metrics?.completionTokens ?? 0) +
                  (result.summary?.metrics?.completionTokens ?? 0),
              },
            }),
            {
              filesScanned: 0,
              foldersProposed: 0,
              moves: 0,
              highConfidence: 0,
              needsReview: 0,
              alreadyFiled: 0,
              metrics: {},
            }
          )
        );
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
        setOrganizeSummary(null);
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
      <div className="relative flex h-full flex-col">
        <LibrarianDecoration />
        <div className="bg-background flex items-center justify-between border-b border-border/60 px-6 py-3">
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
            {/* Fair side margins on a wide window -- the top bar above stays
                full width, only the content column narrows. */}
            <div className="mx-auto h-full w-full max-w-5xl">
              <OrganizationView
                folders={cloudOrganize.folders}
                // Cloud's /organize is plan-only and returns the shared
                // response without desktop's summary block, so there are no
                // counts to show rather than zeroed ones to mislead with.
                summary={null}
                analyzing={cloudOrganize.analyzing}
                canAnalyze={canAnalyze}
                onAnalyze={() => void cloudOrganize.runAnalysis()}
              />
            </div>
          </div>
        ) : (
          <CloudIndexPanel />
        )}
      </div>
    );
  }

  return (
    <div className="relative flex h-full flex-col">
      <LibrarianDecoration />
      {/* Async status changes (a source finishing or failing while the user
          is doing something else) need an explicit announcement -- unlike
          Search/Ask's synchronous UI, nothing here guarantees focus is
          anywhere near the row that just changed. */}
      <div role="status" aria-live="polite" className="sr-only">
        {announcement}
      </div>

      <div className="bg-background flex items-center justify-between border-b border-border/60 px-6 py-3">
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
              {/* Only offered once there is a plan to apply -- and the plan
                  ids are what make it possible, so an analysis that returned
                  none (cloud, or an older API) simply stays read-only. */}
              {organizeFolders !== null && organizeFolders.length > 0 && planIds.length > 0 && (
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
        {/* Fair side margins on a wide window -- the top bar above (title,
            tabs, actions) stays full width; only the content column here
            narrows. */}
        <div className="mx-auto h-full w-full max-w-5xl">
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
            <div className="flex flex-col gap-6">
              <OrganizeFolderPicker
                sources={sources}
                selectedIds={selectedIds}
                onToggle={toggleSourceSelected}
                onOrganize={() => void runAnalysis()}
                organizing={organizing}
              />
              {organizeFolders !== null &&
                (organizeFolders.length === 0 ? (
                  <div className="flex items-center justify-center">
                    <EmptyState
                      className="max-w-md"
                      title="No clusters proposed"
                      description="The organization agent didn't find enough indexed content to group yet."
                    />
                  </div>
                ) : (
                  <div>
                    {organizeSummary && <OrganizationSummaryBar summary={organizeSummary} />}
                    <OrganizationTree
                      folders={organizeFolders}
                      onOpenFile={handleOpenOrganizedFile}
                    />
                  </div>
                ))}
            </div>
          ) : (
            <div className="flex flex-col gap-4">
              {/* Engine-wide, so it sits above the list rather than on a row:
                  there is one pipeline, and pausing pauses all of it. */}
              <IndexingControlPanel />
              <div className="rounded-2xl border border-border/60 bg-card shadow-[var(--shadow-sm)]">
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
      </div>

      <RemoveFolderDialog
        source={pendingRemoval}
        pending={removing}
        onConfirm={() => void confirmRemoval()}
        onOpenChange={(open) => !open && setPendingRemoval(null)}
      />

      <ApplyOrganizationDialog
        folders={confirmingApply}
        summary={organizeSummary}
        pending={applying}
        onConfirm={() => void confirmApply()}
        onOpenChange={(open) => !open && setConfirmingApply(null)}
      />
    </div>
  );
}
