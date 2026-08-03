import { useState } from "react";
import { ChevronDownIcon, FileIcon, FolderIcon } from "lucide-react";

import type { OrganizeFile, OrganizeFolder } from "@/lib/api/real-organize";
import { cn } from "@/lib/utils";

interface OrganizationTreeProps {
  folders: OrganizeFolder[];
  onOpenFile: (file: OrganizeFile) => void;
}

/**
 * AI-proposed clusters, not the filesystem -- each folder here is a semantic
 * grouping the organization agent's plan() step proposed (see
 * real-organize.ts / apps/api/routes/organize.py), over the files' real,
 * currently-valid paths. Nothing has moved yet: this renders the proposal,
 * and applying it is a separate, confirmed step owned by LibraryPage
 * (Apply -> ApplyOrganizationDialog -> POST /organize/apply).
 *
 * Same disclosure pattern as LibrarySourceRow's failed-files list (chevron
 * rotate + conditional render) rather than a new tree component, so
 * expand/collapse behavior and styling stay consistent across Library.
 */
export function OrganizationTree({ folders, onOpenFile }: OrganizationTreeProps) {
  const [expanded, setExpanded] = useState<Set<number>>(() => new Set(folders.map((_, i) => i)));

  function toggle(index: number) {
    setExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(index)) next.delete(index);
      else next.add(index);
      return next;
    });
  }

  return (
    <div className="rounded-lg border border-border/60">
      {folders.map((folder, index) => {
        const isOpen = expanded.has(index);
        return (
          <div
            key={folder.name + index}
            className="border-b border-border/60 px-4 py-3 last:border-b-0"
          >
            <button
              type="button"
              onClick={() => toggle(index)}
              aria-expanded={isOpen}
              className="flex w-full items-center gap-2 text-left"
            >
              <ChevronDownIcon
                className={cn("size-3.5 shrink-0 transition-transform", isOpen && "rotate-180")}
                aria-hidden="true"
              />
              <FolderIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
              <span className="truncate text-sm font-semibold">{folder.name}</span>
              <span className="ml-auto shrink-0 font-mono text-[10px] tracking-wide text-muted-foreground uppercase">
                {folder.files.length} file{folder.files.length !== 1 ? "s" : ""}
              </span>
            </button>
            {folder.rationale && (
              <p className="mt-1 pl-[22px] text-xs text-muted-foreground">{folder.rationale}</p>
            )}
            {isOpen && (
              <ul className="mt-2 space-y-0.5 border-l border-border/60 pl-3">
                {folder.files.map((file) => (
                  <li key={file.path}>
                    <button
                      type="button"
                      onClick={() => onOpenFile(file)}
                      className="flex w-full items-center gap-2 rounded px-2 py-1 text-left text-sm hover:bg-muted"
                    >
                      <FileIcon
                        className="size-3.5 shrink-0 text-muted-foreground"
                        aria-hidden="true"
                      />
                      <span className="truncate">{file.name}</span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>
        );
      })}
    </div>
  );
}
