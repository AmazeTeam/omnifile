import type { GroupedSearchResult } from "@/features/search/lib/group-results";
import { highlightMatches } from "@/features/search/lib/highlight";
import { cn } from "@/lib/utils";

const MAX_STACKED_SNIPPETS = 2;

function extensionOf(path: string): string {
  const name = path.split(/[\\/]/).pop() ?? path;
  const ext = name.split(".").pop();
  return ext && ext !== name ? ext.toUpperCase() : "DOC";
}

function fileNameOf(path: string): string {
  return path.split(/[\\/]/).pop() ?? path;
}

interface ResultRowProps {
  id: string;
  group: GroupedSearchResult;
  query: string;
  selected: boolean;
  onSelect: () => void;
  onOpen: () => void;
}

export function ResultRow({ id, group, query, selected, onSelect, onOpen }: ResultRowProps) {
  const extension = extensionOf(group.best.path);
  const snippets = group.chunks.slice(0, MAX_STACKED_SNIPPETS);
  const extraCount = group.chunks.length - snippets.length;

  return (
    // Deliberately not independently keyboard-operable: this is the
    // roving-selection/combobox pattern (see SearchBar's
    // aria-activedescendant) -- real keyboard focus stays on the search
    // input the whole time, and Up/Down/Enter there already drive
    // everything a keyboard user needs. Click/double-click here are the
    // mouse-only equivalent of that same interaction, not a separate,
    // independently-focusable control.
    // eslint-disable-next-line jsx-a11y/click-events-have-key-events
    <div
      id={id}
      role="option"
      aria-selected={selected}
      tabIndex={-1}
      onClick={onSelect}
      onDoubleClick={onOpen}
      className={cn(
        "flex cursor-default flex-col gap-1.5 rounded-md p-3 transition-colors duration-fast ease-standard",
        selected ? "bg-accent/10 shadow-[inset_2px_0_0_var(--accent)]" : "hover:bg-muted"
      )}
    >
      <div className="flex items-center gap-2">
        <span className="shrink-0 rounded-sm bg-primary px-1 py-0.5 font-mono text-[0.58rem] font-bold text-primary-foreground">
          {extension}
        </span>
        <span className="min-w-0 flex-1 truncate text-sm font-semibold">
          {fileNameOf(group.best.path)}
        </span>
      </div>
      {snippets.map((chunk) => (
        <p
          key={chunk.vectorId}
          className="line-clamp-2 text-xs leading-relaxed text-muted-foreground [&_mark]:rounded-sm [&_mark]:bg-accent/15 [&_mark]:px-0.5 [&_mark]:font-semibold [&_mark]:text-accent [&_mark]:not-italic"
        >
          {highlightMatches(chunk.text, query)}
        </p>
      ))}
      {extraCount > 0 && (
        <p className="text-[0.68rem] text-muted-foreground">
          +{extraCount} more match{extraCount > 1 ? "es" : ""}
        </p>
      )}
      <span className="font-mono text-[0.64rem] text-muted-foreground">
        {[
          group.best.pageNumber != null ? `p.${group.best.pageNumber}` : null,
          group.best.sectionTitle,
        ]
          .filter(Boolean)
          .join(" · ")}
      </span>
    </div>
  );
}
