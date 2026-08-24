import { FolderTreeIcon, SearchIcon, WrenchIcon, type LucideIcon } from "lucide-react";

import type { ToolActivity } from "@/features/ask/state/ask-store";
import type { FilterClause } from "@/lib/api/types";

interface ToolPresentation {
  icon: LucideIcon;
  /** Present-tense verb phrase shown while the call is running, e.g.
   * "Searching your documents". */
  runningLabel: string;
}

const TOOL_PRESENTATION: Record<string, ToolPresentation> = {
  search: { icon: SearchIcon, runningLabel: "Searching your documents" },
  propose_organization: { icon: FolderTreeIcon, runningLabel: "Analyzing the folder" },
};

/** Falls back gracefully for a tool this build doesn't recognize yet -- the
 * backend's tool set can grow (search's own filters are already generated
 * from a registry, see search_tool.py) without a matching frontend release
 * landing first. */
export function toolPresentation(name: string): ToolPresentation {
  return TOOL_PRESENTATION[name] ?? { icon: WrenchIcon, runningLabel: `Using ${name}` };
}

function formatBytes(value: unknown): string {
  const n = Number(value);
  if (!Number.isFinite(n)) return String(value);
  if (n >= 1_073_741_824) return `${(n / 1_073_741_824).toFixed(1)}GB`;
  if (n >= 1_048_576) return `${(n / 1_048_576).toFixed(1)}MB`;
  if (n >= 1024) return `${(n / 1024).toFixed(1)}KB`;
  return `${n}B`;
}

const OPERATOR_SYMBOL: Record<string, string> = { gte: "≥", lte: "≤", eq: "=" };

/** Mirrors the fields modules/retrieval/domain/filter_registry.py defines --
 * see that module for the closed set this can actually receive. */
function formatFilterClause(clause: FilterClause): string {
  const { field, operator, value } = clause;
  if (field === "size_bytes") {
    if (operator === "between" && Array.isArray(value)) {
      return `size ${formatBytes(value[0])}–${formatBytes(value[1])}`;
    }
    return `size ${OPERATOR_SYMBOL[operator] ?? operator} ${formatBytes(value)}`;
  }
  if (field === "extension" && Array.isArray(value)) {
    return `type: ${value.join(", ")}`;
  }
  if (field === "folder") {
    return `in ${String(value)}`;
  }
  if (field === "last_modified" || field === "indexed_at") {
    const label = field === "last_modified" ? "modified" : "indexed";
    if (operator === "between" && Array.isArray(value)) return `${label} ${value[0]}–${value[1]}`;
    return `${label} ${OPERATOR_SYMBOL[operator] ?? operator} ${String(value)}`;
  }
  return `${field} ${operator} ${Array.isArray(value) ? value.join(", ") : String(value)}`;
}

/** Compact one-line description of what the model asked a tool to do --
 * shown next to the running label while a call is in flight. Returns null
 * when there's nothing worth showing (an unrecognized tool with no obvious
 * "main" argument), rather than dumping raw JSON into a calm status row. */
export function formatToolArguments(name: string, args: Record<string, unknown>): string | null {
  if (name === "search") {
    // Trimmed, and dropped entirely if blank: a retry with an empty/
    // whitespace-only query (the model running out of ideas near the tool
    // round budget) rendered as a bare `""` otherwise -- noise, not signal.
    const query = typeof args.query === "string" && args.query.trim() ? args.query.trim() : null;
    const filters = Array.isArray(args.filters) ? (args.filters as FilterClause[]) : [];
    const parts = [query ? `"${query}"` : null, ...filters.map(formatFilterClause)].filter(
      (p): p is string => Boolean(p)
    );
    return parts.length > 0 ? parts.join(" · ") : null;
  }
  if (name === "propose_organization") {
    const folder = typeof args.folder === "string" ? args.folder : null;
    return folder ? (folder.split(/[\\/]/).filter(Boolean).pop() ?? folder) : null;
  }
  return null;
}

const NO_RESULTS_SUMMARY = "No results found";

/** One or more tool calls collapsed into a single displayed row -- see
 * groupToolActivity's docstring for when that happens. `attempts` is 1 for
 * an ungrouped call; a group only ever shows the LATEST call's status/
 * arguments/summary, with the running count alongside it. */
export interface ToolActivityGroup {
  /** Stable across re-renders of the same group: the first call's id. */
  key: string;
  name: string;
  status: ToolActivity["status"];
  arguments: Record<string, unknown>;
  summary?: string;
  attempts: number;
}

/**
 * Collapses a run of consecutive `search` calls that keep finding nothing
 * into one row instead of one per attempt -- the model retrying a search
 * with a slightly different query after an empty result is a single
 * ongoing effort from the user's point of view, not three separate
 * searches worth three separate status lines (reported directly: showing
 * each attempt as its own permanent row read as noisy and repetitive).
 *
 * A call only joins the current group if the group's last known state is
 * itself an empty `search` result -- the moment a call in the streak finds
 * something (or returns any other outcome, e.g. an "Invalid filter"
 * message), the streak ends and the next call starts its own row. Two
 * calls that are simultaneously in flight (the model requested more than
 * one tool_call in the same round) never merge into each other while both
 * are still unresolved -- only a *confirmed* empty result licenses folding
 * the next attempt into it.
 */
export function groupToolActivity(activities: ToolActivity[]): ToolActivityGroup[] {
  const groups: ToolActivityGroup[] = [];
  for (const activity of activities) {
    const prev = groups.at(-1);
    const canMerge =
      prev !== undefined &&
      prev.name === "search" &&
      activity.name === "search" &&
      prev.status === "done" &&
      prev.summary === NO_RESULTS_SUMMARY;

    if (canMerge && prev) {
      prev.status = activity.status;
      prev.arguments = activity.arguments;
      prev.summary = activity.summary;
      prev.attempts += 1;
    } else {
      groups.push({
        key: activity.callId,
        name: activity.name,
        status: activity.status,
        arguments: activity.arguments,
        summary: activity.summary,
        attempts: 1,
      });
    }
  }
  return groups;
}
