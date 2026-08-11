import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowRightIcon,
  CircleCheckIcon,
  ClockIcon,
  FileTextIcon,
  FolderPlusIcon,
  LibraryBigIcon,
} from "lucide-react";
import { motion, useReducedMotion } from "motion/react";

import { AskIcon, SearchIcon } from "@/app/nav-icons";
import { iconMark } from "@/assets/branding";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { InputGroup, InputGroupAddon, InputGroupInput } from "@/components/ui/input-group";
import { EmptyState } from "@/components/shared/empty-state";
import { SuggestedQueryChip } from "@/components/shared/suggested-query-chip";
import { QuickActionCard } from "@/features/home/components/QuickActionCard";
import { StatCard } from "@/features/home/components/StatCard";
import { useAsk } from "@/features/ask/hooks/use-ask";
import { useAskTransitionStore } from "@/features/ask/state/ask-transition-store";
import { useCloudIndex } from "@/features/library/hooks/use-cloud-index";
import { useLibrary } from "@/features/library/hooks/use-library";
import type { LibrarySource } from "@/lib/api";
import { useSearchSessionStore } from "@/features/search/state/search-store";
import { useBackendModeStore } from "@/lib/api/backend-mode";
import { getSettings } from "@/lib/api/real-settings";
import { useBackendHealth } from "@/lib/api/use-backend-health";
import { useSlashFocus } from "@/lib/hooks/use-slash-focus";
import { fadeInUp, staggerContainer } from "@/lib/motion";
import { cn, formatRelativeTime } from "@/lib/utils";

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
 *
 * Visual-overhaul pass: hero moved to the new --text-5xl scale with the
 * unconditional serif treatment, entrance choreographed via lib/motion.ts
 * (each major section fades/rises in, staggered), search/quick-action/chip
 * surfaces rebuilt on the shared Card primitive. Functionally unchanged --
 * same launch()/mode/value state, same routes, same data sources.
 */
export function HomePage() {
  const prefersReducedMotion = useReducedMotion();
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const health = useBackendHealth();
  const backendDown = !health.isLoading && !health.data?.reachable;

  const navigate = useNavigate();
  // Defaults to "ask": Ask is the flagship, citation-backed answer -- the
  // one thing a plain file browser can't do. The two quick-action cards
  // below cover the explicit Search entry point without a second toggle.
  const [mode, setMode] = useState<LaunchMode>("ask");
  const [value, setValue] = useState("");
  const { submit: submitAsk } = useAsk();
  const setSearchQuery = useSearchSessionStore((s) => s.setQuery);
  const startAskTransition = useAskTransitionStore((s) => s.start);
  useSlashFocus("home-input");

  function launch(override?: string) {
    const trimmed = (override ?? value).trim();
    if (!trimmed || backendDown) return;
    if (mode === "ask") {
      // getElementById, not a ref -- this is a one-off synchronous read at
      // the moment of submit, not something rendered from on every render,
      // and InputGroup (input-group.tsx) is a plain function component
      // that doesn't forward refs. Captured before submit()/navigate():
      // Home is about to unmount, and there's no DOM element left
      // afterward for AskPage to measure "where this came from." Skipped
      // under reduced-motion, matching use-interactive-background.ts's own
      // convention of opting out at the source rather than a downstream
      // check: with nothing in the store, AskPage's overlay logic never
      // triggers at all.
      const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      const box = document.getElementById("home-composer-box");
      if (!reduceMotion && box) {
        const rect = box.getBoundingClientRect();
        startAskTransition({
          question: trimmed,
          originRect: { top: rect.top, left: rect.left, width: rect.width, height: rect.height },
        });
      }
      void submitAsk(trimmed);
      navigate("/ask");
    } else {
      setSearchQuery(trimmed);
      navigate("/search");
    }
    setValue("");
  }

  return (
    // No overflow-y-auto/h-full of its own -- AppShell's <main> is the one
    // scroll owner (and the one place the scrollbar styling in index.css
    // sits flush to the real window edge). A second, narrower scroll
    // container here previously put Home's own scrollbar at the edge of
    // this centered column instead of the window.
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-16 px-6 pb-16">
      <motion.div
        className="relative flex flex-col items-center gap-4 pt-[37vh] text-center"
        variants={staggerContainer}
        initial="hidden"
        animate="visible"
      >
        {/* Behind the headline on purpose -- deliberately overlapping the
            text rather than sitting politely above it, though nudged up
            further than a plain center-on-the-pt-line placement would put
            it (half its height plus another 50%, not 40%) specifically to
            keep that overlap light -- the headline/paragraph/composer/cards
            below are untouched, so this is the only knob for how much the
            two interfere. Centered horizontally via left-1/2 plus a fixed
            -ml (not translate(-50%), which would fight the wobble below for
            the same `transform` property). The circle patch and the logo
            image both live inside this one wobbling wrapper as plain
            (non-motion) children, sized/centered with simple inset
            utilities -- previously they were two independently-positioned
            motion elements, which could drift out of sync since only the
            image itself wobbled. Now there is exactly one thing moving, so
            the patch can never be caught lagging behind it. Idle wobble --
            little bursts of translation/rotation in different directions,
            looping continuously, purely decorative (never conveys state) so
            it's fully skipped rather than just shortened under
            prefers-reduced-motion. */}
        <motion.div
          className="pointer-events-none absolute top-[calc(37vh-310px)] left-1/2 z-0 -ml-[155px] h-[310px] w-[310px] select-none"
          animate={
            prefersReducedMotion
              ? undefined
              : {
                  x: [0, 3, -2, 3, -2, 1, 0],
                  y: [0, -2, 3, -1, 2, -3, 0],
                  rotate: [0, -3, 3, -2, 3, -3, 0],
                }
          }
          transition={{ duration: 11, repeat: Infinity, ease: "easeInOut" }}
        >
          {/* Backing circle sitting between the app-wide dot-grid (behind
              everything) and the logo image itself -- without it, the
              grid's dots show straight through the logo art's own soft/
              translucent glow regions, which reads as "grid painted on the
              logo" rather than the logo simply sitting in front of it.
              bg-background is the solid base (still opaque -- this can't be
              see-through, or the grid problem comes right back); bg-app-
              ambient layers the same brand/cyan radial wash the rest of the
              page washes with on top of that base color, so the patch picks
              up a hint of the same light-blue tint instead of reading as a
              flat, neutral cutout against it. Inset further from the
              image's own edges than the ring itself needs (14px, was 9px)
              so the patch reads as smaller than the ring's outer border,
              not a same-size disc traced exactly onto it. */}
          <div
            aria-hidden="true"
            className="bg-background bg-app-ambient absolute inset-[14px] rounded-full"
          />
          <img src={iconMark} alt="" aria-hidden="true" className="absolute inset-0 size-full" />
        </motion.div>

        <motion.div
          variants={fadeInUp}
          className="relative z-10 flex flex-col items-center gap-4"
        >
          <h1
            data-heading="display"
            className="text-5xl font-semibold tracking-tight text-foreground"
          >
            Your Local <span className="text-primary">AI Search Engine</span>
          </h1>
          <p className="max-w-md text-sm text-muted-foreground">
            Search your documents or ask a question to get accurate answers.
          </p>
        </motion.div>

        <motion.div variants={fadeInUp} className="relative z-10 w-full">
          <InputGroup
            id="home-composer-box"
            className={cn(
              "h-[60px] w-full rounded-2xl border-border px-2 shadow-[var(--shadow-md)]",
              // !important, not another targeted override: InputGroup's own
              // base styles set the background from several different
              // variant combinations (dark:bg-input/30, has-disabled:bg-
              // input/50, dark:has-disabled:bg-input/80 among them, since
              // this bar always contains the submit arrow button, which
              // starts disabled with an empty input) -- chasing each one
              // individually kept missing a combination and leaving the
              // grid visible through the gap. One unconditional override
              // beats all of them regardless of which variant is live.
              // has-disabled:opacity-50 is the one that actually mattered
              // most here and was missed the first time around: it fades
              // the *whole box* (border, icon, placeholder text, and the
              // bg-card fix above) to 50%, not just the background-color,
              // which is exactly why the bar looked washed-out with the
              // grid bleeding through right up until there was text in it
              // (the moment the submit button stops being disabled).
              "bg-card! opacity-100!",
              "transition-[box-shadow,border-color] duration-base ease-standard",
              "has-[[data-slot=input-group-control]:focus-visible]:border-ring has-[[data-slot=input-group-control]:focus-visible]:ring-3 has-[[data-slot=input-group-control]:focus-visible]:ring-ring/20"
            )}
          >
            <InputGroupAddon className="pl-3">
              {mode === "ask" ? (
                <AskIcon className="size-5 text-muted-foreground" aria-hidden="true" />
              ) : (
                <SearchIcon className="size-5 text-muted-foreground" aria-hidden="true" />
              )}
            </InputGroupAddon>
            <InputGroupInput
              id="home-input"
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
              className="text-base placeholder:text-muted-foreground"
            />
            <InputGroupAddon align="inline-end" className="pr-2">
              <Button
                size="icon-sm"
                className="rounded-lg"
                onClick={() => launch()}
                disabled={backendDown || !value.trim()}
              >
                <ArrowRightIcon aria-hidden="true" />
              </Button>
            </InputGroupAddon>
          </InputGroup>
        </motion.div>

        {/* relative z-10: without it these sat behind the (much bigger,
            now-solid) logo above whenever it overlapped this far down --
            the logo's z-0 lost to these only when both actually competed in
            the same stacking context, which wasn't reliably the case. */}
        <motion.div
          variants={fadeInUp}
          className="relative z-10 grid w-full grid-cols-1 gap-3 sm:grid-cols-2"
        >
          <QuickActionCard
            icon={SearchIcon}
            title="Search"
            description="Find documents and information instantly."
            onClick={() => {
              setMode("search");
              navigate("/search");
            }}
          />
          <QuickActionCard
            icon={AskIcon}
            title="Ask"
            description="Get answers from your documents."
            onClick={() => {
              setMode("ask");
              navigate("/ask");
            }}
          />
        </motion.div>

        <motion.div variants={fadeInUp} className="relative z-10 w-full">
          <h2 className="mb-2 text-left text-xs font-semibold tracking-wide text-muted-foreground uppercase">
            Try asking
          </h2>
          <motion.div
            className="grid grid-cols-1 gap-2 sm:grid-cols-2"
            variants={staggerContainer}
            initial="hidden"
            animate="visible"
          >
            {SUGGESTED_QUERIES.map((suggestion) => (
              <motion.div key={suggestion.query} variants={fadeInUp}>
                <SuggestedQueryChip
                  query={suggestion.query}
                  description={suggestion.description}
                  // Fills the input and runs it immediately -- a suggestion
                  // is a complete, pre-vetted query, not a partial draft the
                  // user still needs to review before submitting.
                  onClick={() => {
                    setValue(suggestion.query);
                    launch(suggestion.query);
                  }}
                />
              </motion.div>
            ))}
          </motion.div>
        </motion.div>
      </motion.div>

      {cloudModeEnabled ? <CloudStatus /> : <DesktopStatus backendDown={backendDown} />}
    </div>
  );
}

/** Real examples of what OmniFile can search today -- documents and images
 * only (the backend doesn't index video/audio/code yet), so every example
 * here must be something that would actually return a result, not aspirational
 * copy for a capability that doesn't exist. */
const SUGGESTED_QUERIES: { query: string; description: string }[] = [
  { query: "Find invoices from last month", description: "Search by date and document type" },
  {
    query: "Images containing a red car",
    description: "Search visual content, not just filenames",
  },
  { query: "Show PDFs mentioning PostgreSQL", description: "Search by file type and keyword" },
  {
    query: "What does my contract say about termination?",
    description: "Ask a question, get a cited answer",
  },
];

/**
 * "Recently indexed" -- honest scope decision (visual-overhaul pass): no
 * backend endpoint returns individual recently-indexed *files* sorted by
 * recency (Library's Source is folder-level; the only per-file-recency-
 * shaped data anywhere is Search's /search endpoint, which requires a real
 * query and isn't a browse/listing endpoint). Built on existing data only
 * (no backend changes) means this surfaces the most recently synced
 * *sources* (folders), not fabricated individual file thumbnails.
 */
function RecentlyIndexed({ sources }: { sources: LibrarySource[] }) {
  const recent = sources
    .filter((s): s is LibrarySource & { lastIndexedAt: string } => !!s.lastIndexedAt)
    .sort((a, b) => b.lastIndexedAt.localeCompare(a.lastIndexedAt))
    .slice(0, 3);

  if (recent.length === 0) return null;

  return (
    <div className="flex flex-col gap-3">
      <h2 className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
        Recently indexed
      </h2>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        {recent.map((source) => (
          <Card key={source.id} interactive asChild>
            <Link to="/library" className="flex flex-col gap-1 p-4">
              <span className="flex items-center gap-2 text-sm font-medium text-foreground">
                <LibraryBigIcon className="size-3.5 shrink-0 text-muted-foreground" aria-hidden="true" />
                <span className="truncate">{source.displayName}</span>
              </span>
              <span className="text-xs text-muted-foreground">
                {source.documentCount != null
                  ? `${source.documentCount} document${source.documentCount === 1 ? "" : "s"} · `
                  : ""}
                {formatRelativeTime(source.lastIndexedAt)}
              </span>
            </Link>
          </Card>
        ))}
      </div>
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
  const pendingCount = sources.filter((s) => s.health === "pending").length;
  const documentsTotal = sources.reduce((sum, s) => sum + (s.documentCount ?? 0), 0);
  const lastSyncedIso = sources
    .map((s) => s.lastIndexedAt)
    .filter((iso): iso is string => !!iso)
    .sort()
    .at(-1);

  // pendingCount checked last: a folder just picked, not yet started (see
  // SourceHealth's "pending" comment), isn't "up to date" -- it hasn't been
  // indexed at all yet, and saying otherwise here would contradict Library's
  // own "Not started" badge for the same source.
  const libraryStatus =
    indexingCount > 0
      ? `${indexingCount} indexing`
      : failedSourceCount > 0
        ? `${failedSourceCount} failed`
        : pendingCount > 0
          ? `${pendingCount} not started`
          : "All libraries are up to date";
  const libraryTone =
    indexingCount > 0
      ? "neutral"
      : failedSourceCount > 0
        ? "danger"
        : pendingCount > 0
          ? "neutral"
          : "success";

  return (
    <div className="flex flex-col gap-8">
      <div className="flex flex-col gap-3">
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
            status={libraryStatus}
            tone={libraryTone}
            to="/library"
          />
          <StatCard
            icon={FileTextIcon}
            label="Documents"
            value={String(documentsTotal)}
            caption={`Across ${sources.length} librar${sources.length === 1 ? "y" : "ies"}`}
            to="/library"
          />
          <StatCard
            icon={ClockIcon}
            label="Last synced"
            value={formatRelativeTime(lastSyncedIso) ?? "—"}
            status={lastSyncedIso ? "All libraries are current" : "Nothing synced yet"}
            tone={lastSyncedIso ? "success" : "neutral"}
            to="/library"
          />
          <StatCard
            icon={CircleCheckIcon}
            label="System status"
            value={backendDown ? "Offline" : "All up to date"}
            status={
              backendDown
                ? "Backend unreachable"
                : settingsQuery.data
                  ? `${settingsQuery.data.provider} · ${settingsQuery.data.model}`
                  : "Everything is running smoothly"
            }
            tone={backendDown ? "danger" : "success"}
            to="/settings"
          />
        </div>
      </div>

      <RecentlyIndexed sources={sources} />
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
        caption={connection.folderName ?? undefined}
        to="/library"
      />
      <StatCard
        icon={ClockIcon}
        label="Sync status"
        value={isRunning ? "Indexing…" : "Up to date"}
        status={isRunning ? "Indexing now" : "All up to date"}
        tone={isRunning ? "neutral" : "success"}
        to="/library"
      />
    </div>
  );
}
