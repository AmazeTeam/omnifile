import { useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  ArrowRightIcon,
  CircleCheckIcon,
  ClockIcon,
  FileTextIcon,
  FolderPlusIcon,
  LibraryBigIcon,
} from "lucide-react";

import { AskIcon, SearchIcon } from "@/app/nav-icons";
import { Button } from "@/components/ui/button";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { Tabs, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { EmptyState } from "@/components/shared/empty-state";
import { StatCard } from "@/features/home/components/StatCard";
import { useAsk } from "@/features/ask/hooks/use-ask";
import { useCloudIndex } from "@/features/library/hooks/use-cloud-index";
import { useLibrary } from "@/features/library/hooks/use-library";
import { useSearchSessionStore } from "@/features/search/state/search-store";
import { useBackendModeStore } from "@/lib/api/backend-mode";
import { getSettings } from "@/lib/api/real-settings";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { formatRelativeTime } from "@/lib/utils";
import { useQuery } from "@tanstack/react-query";

type LaunchMode = "ask" | "search";

/**
 * Landing screen: orient (what does the knowledge base look like right
 * now), then act (ask/search immediately, or jump to the one thing Home
 * doesn't cover -- adding a folder). Every value below is read from the
 * same state Search/Ask/Library/Settings already use -- nothing here is a
 * second source of truth, and nothing is fabricated for the sake of having
 * four cards. See docs/DESIGN_PRINCIPLES.md's "Context never disappears":
 * submitting here writes into the same session stores Search/Ask read from,
 * so navigating there shows the real result, not a second submission.
 */
export function HomePage() {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const health = useBackendHealth();
  const backendDown = !health.isLoading && !health.data?.reachable;

  const navigate = useNavigate();
  const [mode, setMode] = useState<LaunchMode>("ask");
  const [value, setValue] = useState("");
  const { submit: submitAsk } = useAsk();
  const setSearchQuery = useSearchSessionStore((s) => s.setQuery);

  function launch() {
    const trimmed = value.trim();
    if (!trimmed || backendDown) return;
    if (mode === "ask") {
      void submitAsk(trimmed);
      navigate("/ask");
    } else {
      setSearchQuery(trimmed);
      navigate("/search");
    }
    setValue("");
  }

  return (
    <div className="mx-auto flex h-full max-w-3xl flex-col gap-8 overflow-y-auto px-6 py-10">
      <div className="flex flex-col items-center gap-4 text-center">
        <h1 className="text-2xl font-semibold text-foreground">
          Search your files, or ask a question
        </h1>
        <p className="max-w-md text-sm text-muted-foreground">
          Answers come only from what you've indexed, with citations back to the source.
        </p>

        <Tabs value={mode} onValueChange={(v) => setMode(v as LaunchMode)}>
          <TabsList>
            <TabsTrigger value="ask">
              <AskIcon className="size-3.5" aria-hidden="true" />
              Ask
            </TabsTrigger>
            <TabsTrigger value="search">
              <SearchIcon className="size-3.5" aria-hidden="true" />
              Search
            </TabsTrigger>
          </TabsList>
        </Tabs>

        <InputGroup className="h-[58px] w-full rounded-xl border-border bg-card px-1.5 shadow-sm transition-[box-shadow,border-color] duration-base ease-standard has-[[data-slot=input-group-control]:focus-visible]:border-ring has-[[data-slot=input-group-control]:focus-visible]:ring-3 has-[[data-slot=input-group-control]:focus-visible]:ring-ring/20">
          <InputGroupAddon className="pl-2.5">
            {mode === "ask" ? (
              <AskIcon className="size-5" aria-hidden="true" />
            ) : (
              <SearchIcon className="size-5" aria-hidden="true" />
            )}
          </InputGroupAddon>
          <InputGroupInput
            value={value}
            onChange={(e) => setValue(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter") {
                e.preventDefault();
                launch();
              }
            }}
            placeholder={mode === "ask" ? "Ask about your documents…" : "Search your files…"}
            aria-label={mode === "ask" ? "Ask a question" : "Search your files"}
            autoComplete="off"
            // eslint-disable-next-line jsx-a11y/no-autofocus
            autoFocus
            disabled={backendDown}
            className="text-lg font-semibold placeholder:font-normal placeholder:text-muted-foreground placeholder:italic"
          />
          <InputGroupAddon align="inline-end" className="pr-2">
            <Button size="icon-sm" onClick={launch} disabled={backendDown || !value.trim()}>
              <ArrowRightIcon aria-hidden="true" />
            </Button>
          </InputGroupAddon>
        </InputGroup>
      </div>

      {cloudModeEnabled ? <CloudStatus /> : <DesktopStatus backendDown={backendDown} />}
    </div>
  );
}

/** Desktop mode: Library's own Source list is the source of truth -- these
 * cards read the same persisted store (see library-store.ts), never a
 * separate fetch, so they can't disagree with what Library itself shows. */
function DesktopStatus({ backendDown }: { backendDown: boolean }) {
  const { sources, addFolder } = useLibrary();
  const settingsQuery = useQuery({
    queryKey: ["settings"],
    queryFn: getSettings,
    enabled: !backendDown,
    staleTime: 30_000,
  });

  if (sources.length === 0) {
    return (
      <div className="flex flex-1 items-center justify-center">
        <EmptyState
          className="max-w-md"
          icon={<LibraryBigIcon className="size-6" aria-hidden="true" />}
          title="Nothing indexed yet"
          description="Add a folder to make its documents searchable and askable."
          action={
            <Button size="sm" onClick={() => void addFolder()} disabled={backendDown}>
              <FolderPlusIcon aria-hidden="true" />
              Add folder
            </Button>
          }
        />
      </div>
    );
  }

  const indexingCount = sources.filter((s) => s.health === "indexing").length;
  const failedSourceCount = sources.filter((s) => s.health === "failed").length;
  const documentsTotal = sources.reduce((sum, s) => sum + (s.documentCount ?? 0), 0);
  const lastSyncedIso = sources
    .map((s) => s.lastIndexedAt)
    .filter((iso): iso is string => !!iso)
    .sort()
    .at(-1);

  const libraryDetail =
    indexingCount > 0
      ? `${indexingCount} indexing`
      : failedSourceCount > 0
        ? `${failedSourceCount} failed`
        : "All up to date";
  const libraryTone = indexingCount > 0 ? "neutral" : failedSourceCount > 0 ? "danger" : "success";

  return (
    <div className="flex flex-col gap-4">
      <div className="flex items-center justify-between">
        <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
          Knowledge base
        </h2>
        <Button size="sm" variant="outline" onClick={() => void addFolder()} disabled={backendDown}>
          <FolderPlusIcon aria-hidden="true" />
          Add folder
        </Button>
      </div>
      <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <StatCard
          icon={LibraryBigIcon}
          label={sources.length === 1 ? "Library" : "Libraries"}
          value={String(sources.length)}
          detail={libraryDetail}
          tone={libraryTone}
          to="/library"
        />
        <StatCard
          icon={FileTextIcon}
          label="Documents"
          value={String(documentsTotal)}
          detail={`across ${sources.length} librar${sources.length === 1 ? "y" : "ies"}`}
          to="/library"
        />
        <StatCard
          icon={ClockIcon}
          label="Last synced"
          value={formatRelativeTime(lastSyncedIso) ?? "—"}
          detail={lastSyncedIso ? "most recent sync" : "nothing synced yet"}
          to="/library"
        />
        <StatCard
          icon={CircleCheckIcon}
          label="System status"
          value={backendDown ? "Offline" : "Online"}
          detail={
            backendDown
              ? "Backend unreachable"
              : settingsQuery.data
                ? `${settingsQuery.data.provider} · ${settingsQuery.data.model}`
                : undefined
          }
          tone={backendDown ? "danger" : "success"}
          to="/settings"
        />
      </div>
    </div>
  );
}

/** Cloud mode: one Drive folder, not a Source list -- see
 * CloudIndexPanel.tsx for the same data used as Library's own screen. */
function CloudStatus() {
  const { connection, status } = useCloudIndex();

  if (!connection?.connected) {
    return (
      <div className="flex flex-1 items-center justify-center">
        <EmptyState
          className="max-w-md"
          icon={<LibraryBigIcon className="size-6" aria-hidden="true" />}
          title="No Drive folder connected"
          description="Connect a Google Drive folder in Settings before indexing."
          action={
            <Button size="sm" onClick={() => window.location.assign("#/settings")}>
              Go to Settings
            </Button>
          }
        />
      </div>
    );
  }

  const done = status?.counts?.done ?? 0;
  const isRunning = status?.active ?? false;

  return (
    <div className="grid grid-cols-2 gap-3">
      <StatCard
        icon={FileTextIcon}
        label="Documents"
        value={String(done)}
        detail={connection.folderName ?? undefined}
        to="/library"
      />
      <StatCard
        icon={ClockIcon}
        label="Sync status"
        value={isRunning ? "Indexing…" : "Up to date"}
        tone={isRunning ? "neutral" : "success"}
        to="/library"
      />
    </div>
  );
}
