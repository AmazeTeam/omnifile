import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/shared/empty-state";
import { fileNameOf, fileTypeOf } from "@/features/search/lib/file-type";
import type { GroupedSearchResult } from "@/features/search/lib/group-results";
import { highlightMatches } from "@/features/search/lib/highlight";
import { runPlatformAction } from "@/lib/platform-action";
import { platform } from "@/lib/platform";

interface InspectorPanelProps {
  group: GroupedSearchResult | null;
  query: string;
  /** Opens the result at its matched passage. Owned by SearchPage, which
   * also handles opening from the results list, so both entry points land
   * in the same place. */
  onOpen: () => void;
}

function formatDate(iso: string | undefined): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    year: "numeric",
  }).format(new Date(iso));
}

/**
 * Same fields as before (Path/Page/Section/Modified/Indexed/Type), same
 * three actions (Open/Reveal/Copy Path) -- both are exactly what apps/api's
 * /search response and the desktop platform adapter actually support
 * today. No cloud-specific actions ("Open in Google Drive", "Copy Link"):
 * neither the cloud backend's search response nor any platform adapter
 * exposes a Drive link, so adding them would be new, unimplemented
 * functionality, not a UI change -- see docs/UI_ARCHITECTURE.md.
 */
export function InspectorPanel({ group, query, onOpen }: InspectorPanelProps) {
  if (!group) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState title="No result selected" description="Choose a result to inspect it here." />
      </div>
    );
  }

  const { best } = group;
  const fileName = fileNameOf(best.path);
  const fileType = fileTypeOf(best.path);

  return (
    <div className="flex h-full flex-col">
      {/* Scrolls independently of the fixed action bar below -- a long
          matched-text passage must never push Open/Reveal/Copy Path
          off-screen. */}
      <div className="min-h-0 flex-1 overflow-y-auto p-6">
        <div className="mb-5 flex items-start gap-3">
          <span
            className={`flex size-12 shrink-0 items-center justify-center rounded-lg ${fileType.badgeClassName}`}
          >
            <fileType.icon className="size-5" aria-hidden="true" />
          </span>
          <div className="min-w-0">
            <p className="font-mono text-[0.62rem] tracking-wide text-muted-foreground uppercase">
              Document
            </p>
            <h2 className="truncate text-base font-bold text-foreground" title={fileName}>
              {fileName}
            </h2>
          </div>
        </div>

        <dl className="flex flex-col gap-1.5 text-xs">
          <MetaRow label="Path" value={best.path} title={best.path} mono />
          <MetaRow label="Modified" value={formatDate(best.modifiedAt)} />
          <MetaRow label="Indexed" value={formatDate(best.indexedAt)} />
          <MetaRow label="Page" value={best.pageNumber != null ? String(best.pageNumber) : "—"} />
          <MetaRow label="Section" value={best.sectionTitle ?? "—"} />
          <MetaRow label="Type" value={fileType.label} />
        </dl>

        <div className="my-5 h-px bg-border" />

        <p className="mb-2 font-mono text-[0.64rem] tracking-wide text-accent uppercase">
          Matched text
        </p>
        <p className="text-sm leading-relaxed text-foreground [&_mark]:rounded-sm [&_mark]:bg-accent/25 [&_mark]:px-0.5 [&_mark]:font-bold [&_mark]:text-accent [&_mark]:not-italic">
          {highlightMatches(best.text, query)}
        </p>
      </div>

      <div className="flex shrink-0 gap-2 border-t border-border bg-card p-4">
        <Button onClick={onOpen}>Open</Button>
        <Button
          variant="outline"
          onClick={() =>
            runPlatformAction(() => platform.revealFile({ path: best.path }), "reveal the file")
          }
        >
          Reveal in Folder
        </Button>
        <Button
          variant="ghost"
          onClick={async () => {
            await navigator.clipboard.writeText(best.path);
            toast.success("Path copied");
          }}
        >
          Copy Path
        </Button>
      </div>
    </div>
  );
}

function MetaRow({
  label,
  value,
  title,
  mono,
}: {
  label: string;
  value: string;
  title?: string;
  mono?: boolean;
}) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-border-subtle pb-1.5">
      <dt className="shrink-0 font-mono text-[0.64rem] tracking-wide text-muted-foreground uppercase">
        {label}
      </dt>
      <dd
        className={`truncate text-right font-semibold text-foreground ${mono ? "font-mono text-[0.7rem]" : ""}`}
        title={title}
      >
        {value}
      </dd>
    </div>
  );
}
