import { useState } from "react";
import { ChevronDownIcon, FileIcon, FolderIcon } from "lucide-react";

import type {
  OrganizeConfidence,
  OrganizeFile,
  OrganizeFolder,
} from "@/lib/api/real-organize";
import { cn } from "@/lib/utils";

interface OrganizationTreeProps {
  folders: OrganizeFolder[];
  onOpenFile: (file: OrganizeFile) => void;
}

/**
 * AI-proposed folders, not the filesystem -- each node here is a semantic
 * grouping the organization agent's plan() step proposed (see
 * real-organize.ts / apps/api/routes/organize.py), over the files' real,
 * currently-valid paths. Nothing has moved yet: this renders the proposal,
 * and applying it is a separate, confirmed step owned by LibraryPage
 * (Apply -> ApplyOrganizationDialog -> POST /organize/apply).
 *
 * The proposal is a real hierarchy now ("AI/Computer Vision"), so this renders
 * recursively. Depth is bounded server-side by AgentConfig.max_depth, which is
 * why plain recursion is safe here without a depth guard of its own.
 *
 * Same disclosure pattern as LibrarySourceRow's failed-files list (chevron
 * rotate + conditional render) rather than a new tree component, so
 * expand/collapse behavior and styling stay consistent across Library.
 */
export function OrganizationTree({ folders, onOpenFile }: OrganizationTreeProps) {
  return (
    <div className="rounded-lg border border-border/60">
      {folders.map((folder) => (
        <div
          key={folder.path || folder.name}
          className="border-b border-border/60 px-4 py-3 last:border-b-0"
        >
          <FolderNode folder={folder} depth={0} onOpenFile={onOpenFile} />
        </div>
      ))}
    </div>
  );
}

/**
 * Only "low" and "unknown" get a badge. A badge on every row would make the
 * common, healthy case noisy and train the eye to skip the badge entirely --
 * which is precisely when the two that matter would stop being noticed.
 */
const CONFIDENCE_LABEL: Partial<Record<OrganizeConfidence, string>> = {
  low: "Low confidence",
  unknown: "Needs review",
};

function ConfidenceBadge({ confidence }: { confidence: OrganizeConfidence }) {
  const label = CONFIDENCE_LABEL[confidence];
  if (!label) return null;
  return (
    <span className="shrink-0 rounded bg-amber-500/15 px-1.5 py-0.5 text-[10px] font-medium text-amber-600 dark:text-amber-400">
      {label}
    </span>
  );
}

interface FolderNodeProps {
  folder: OrganizeFolder;
  depth: number;
  onOpenFile: (file: OrganizeFile) => void;
}

function FolderNode({ folder, depth, onOpenFile }: FolderNodeProps) {
  // Top two levels open, deeper ones collapsed: a fully-expanded three-level
  // taxonomy over a few hundred files is a wall of text, and the parent names
  // are the part that has to be scannable.
  const [isOpen, setIsOpen] = useState(depth < 2);
  const hasChildren = folder.children.length > 0 || folder.files.length > 0;

  return (
    <div className={cn(depth > 0 && "mt-2")}>
      <button
        type="button"
        onClick={() => setIsOpen((open) => !open)}
        aria-expanded={isOpen}
        disabled={!hasChildren}
        className="flex w-full items-center gap-2 text-left"
      >
        <ChevronDownIcon
          className={cn(
            "size-3.5 shrink-0 transition-transform",
            !isOpen && "-rotate-90",
            !hasChildren && "opacity-0"
          )}
          aria-hidden="true"
        />
        <FolderIcon className="size-4 shrink-0 text-muted-foreground" aria-hidden="true" />
        <span
          className={cn(
            "truncate text-sm",
            depth === 0 ? "font-semibold" : "font-medium"
          )}
        >
          {folder.name}
        </span>
        <ConfidenceBadge confidence={folder.confidence} />
        <span className="ml-auto shrink-0 font-mono text-[10px] tracking-wide text-muted-foreground uppercase">
          {folder.totalFiles} file{folder.totalFiles !== 1 ? "s" : ""}
        </span>
      </button>

      {folder.rationale && (
        <p className="mt-1 pl-[22px] text-xs text-muted-foreground">{folder.rationale}</p>
      )}

      {isOpen && hasChildren && (
        <div className="mt-2 space-y-0.5 border-l border-border/60 pl-3">
          {folder.children.map((child) => (
            <FolderNode
              key={child.path || child.name}
              folder={child}
              depth={depth + 1}
              onOpenFile={onOpenFile}
            />
          ))}
          <ul className="space-y-0.5">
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
        </div>
      )}
    </div>
  );
}
