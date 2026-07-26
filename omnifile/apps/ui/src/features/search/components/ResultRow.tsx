import { extensionOf, fileNameOf, fileTypeOf, isImagePath } from "@/features/search/lib/file-type";
import type { GroupedSearchResult } from "@/features/search/lib/group-results";
import { highlightMatches } from "@/features/search/lib/highlight";
import { platform } from "@/lib/platform";
import { cn } from "@/lib/utils";

const MAX_STACKED_SNIPPETS = 2;

interface ResultRowProps {
  id: string;
  group: GroupedSearchResult;
  query: string;
  selected: boolean;
  onSelect: () => void;
  onOpen: () => void;
}

export function ResultRow({ id, group, query, selected, onSelect, onOpen }: ResultRowProps) {
  const path = group.best.path;
  const fileType = fileTypeOf(path);
  const isImage = isImagePath(path);
  const thumbnailUrl = isImage ? platform.getAssetUrl({ path }) : null;
  const snippets = group.chunks.slice(0, MAX_STACKED_SNIPPETS);
  const extraCount = group.chunks.length - snippets.length;
  const matchCount = group.chunks.length;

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
        "flex cursor-default gap-3 rounded-lg p-3 transition-colors duration-fast ease-standard",
        selected ? "bg-accent/10 shadow-[inset_2px_0_0_var(--accent)]" : "hover:bg-muted/70"
      )}
    >
      {thumbnailUrl ? (
        <img
          src={thumbnailUrl}
          alt=""
          aria-hidden="true"
          className="size-11 shrink-0 rounded-md border border-border/60 object-cover"
        />
      ) : (
        <span
          className={cn(
            "flex size-11 shrink-0 items-center justify-center rounded-md",
            fileType.badgeClassName
          )}
        >
          <fileType.icon className="size-5" aria-hidden="true" />
        </span>
      )}

      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <div className="flex items-baseline gap-2">
          <span className="min-w-0 flex-1 truncate text-sm font-semibold text-foreground">
            {fileNameOf(path)}
          </span>
          <span className="shrink-0 rounded-sm bg-muted px-1.5 py-0.5 font-mono text-[0.6rem] font-semibold text-muted-foreground uppercase">
            {extensionOf(path) || fileType.label}
          </span>
        </div>

        {snippets.map((chunk) => (
          <p
            key={chunk.vectorId}
            className="line-clamp-2 text-xs leading-relaxed text-muted-foreground [&_mark]:rounded-sm [&_mark]:bg-accent/25 [&_mark]:px-0.5 [&_mark]:font-bold [&_mark]:text-accent [&_mark]:not-italic"
          >
            {highlightMatches(chunk.text, query)}
          </p>
        ))}
        {extraCount > 0 && (
          <p className="text-[0.68rem] text-muted-foreground">
            +{extraCount} more match{extraCount > 1 ? "es" : ""}
          </p>
        )}

        <div className="flex items-center gap-2 pt-0.5 font-mono text-[0.64rem] text-muted-foreground">
          {group.best.pageNumber != null && <span>Page {group.best.pageNumber}</span>}
          {group.best.sectionTitle && (
            <>
              {group.best.pageNumber != null && <span aria-hidden="true">·</span>}
              <span className="truncate">{group.best.sectionTitle}</span>
            </>
          )}
          <span className="ml-auto shrink-0">
            {matchCount} match{matchCount === 1 ? "" : "es"}
          </span>
        </div>
      </div>
    </div>
  );
}
