import { useBackendModeStore } from "@/lib/api/backend-mode";
import { useCloudIndex } from "./use-cloud-index";
import { useIndexedFileCount } from "./use-indexed-file-count";
import { useLibrary } from "./use-library";

/**
 * "Is there anything to search/ask over" -- shared so Search, Ask and Library
 * can't drift on what "nothing indexed" means.
 *
 * Desktop asks the BACKEND first and only falls back to the local source list.
 * It used to be `sources.length > 0` alone, and `sources` is populated purely
 * by this client's own "Add folder" button -- so it answered "did *I* click
 * Add folder", not "is anything indexed". Anyone who indexed via the CLI
 * worker (the documented route in browser mode, which has no folder picker),
 * restored a database, or switched machines was told their populated index was
 * empty while search returned results underneath them.
 *
 * The local list still counts, so a folder that is mid-first-run -- enqueued
 * but with nothing committed to permanent storage yet -- doesn't flash the
 * empty state.
 */
export function useHasIndexedContent(): { hasContent: boolean; isLoading: boolean } {
  const cloudModeEnabled = useBackendModeStore((s) => s.cloudModeEnabled);
  const { sources } = useLibrary();
  const cloud = useCloudIndex();
  const indexed = useIndexedFileCount();

  if (cloudModeEnabled) {
    const done = cloud.status?.counts?.done ?? 0;
    return { hasContent: done > 0, isLoading: cloud.isLoadingStatus };
  }
  // "pending" sources are excluded: a folder that's only been picked, not
  // started (see SourceHealth's "pending" comment), has nothing to search or
  // ask over yet -- counting it here would suppress the empty state for a
  // folder that may sit unindexed for a while if the user is still changing
  // Settings first.
  const startedSources = sources.filter((s) => s.health !== "pending");
  return {
    hasContent: indexed.count > 0 || startedSources.length > 0,
    isLoading: indexed.isLoading && startedSources.length === 0,
  };
}
