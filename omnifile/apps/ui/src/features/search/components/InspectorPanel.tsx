import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { EmptyState } from "@/components/shared/empty-state";
import type { GroupedSearchResult } from "@/features/search/lib/group-results";
import { highlightMatches } from "@/features/search/lib/highlight";
import { runPlatformAction } from "@/features/search/lib/platform-action";
import { platform } from "@/lib/platform";

interface InspectorPanelProps {
  group: GroupedSearchResult | null;
  query: string;
}

function formatDate(iso: string | undefined): string {
  if (!iso) return "—";
  return new Intl.DateTimeFormat(undefined, { month: "short", day: "numeric" }).format(
    new Date(iso)
  );
}

function extensionOf(path: string): string {
  const name = path.split(/[\\/]/).pop() ?? path;
  const ext = name.split(".").pop();
  return ext && ext !== name ? ext.toUpperCase() : "DOC";
}

export function InspectorPanel({ group, query }: InspectorPanelProps) {
  if (!group) {
    return (
      <div className="flex h-full items-center justify-center p-6">
        <EmptyState title="No result selected" description="Choose a result to inspect it here." />
      </div>
    );
  }

  const { best } = group;
  const fileName = best.path.split(/[\\/]/).pop() ?? best.path;

  return (
    <div className="flex h-full flex-col p-5">
      <p className="mb-1 font-mono text-[0.62rem] tracking-wide text-muted-foreground uppercase">
        Document
      </p>
      <h2 className="mb-4 truncate text-base font-bold" title={fileName}>
        {fileName}
      </h2>

      <dl className="grid grid-cols-2 gap-x-6 text-xs">
        <div className="flex flex-col gap-1.5">
          <MetaRow label="Path" value={best.path} title={best.path} />
          <MetaRow label="Page" value={best.pageNumber != null ? String(best.pageNumber) : "—"} />
          <MetaRow label="Section" value={best.sectionTitle ?? "—"} />
        </div>
        <div className="flex flex-col gap-1.5">
          <MetaRow label="Modified" value={formatDate(best.modifiedAt)} />
          <MetaRow label="Indexed" value={formatDate(best.indexedAt)} />
          <MetaRow label="Type" value={extensionOf(best.path)} />
        </div>
      </dl>

      <div className="my-4 h-px bg-border" />

      <p className="mb-2 font-mono text-[0.64rem] tracking-wide text-accent uppercase">
        Matched text
      </p>
      <p className="text-sm leading-relaxed [&_mark]:rounded-sm [&_mark]:bg-accent/15 [&_mark]:px-0.5 [&_mark]:font-semibold [&_mark]:text-accent [&_mark]:not-italic">
        {highlightMatches(best.text, query)}
      </p>

      <div className="mt-auto flex gap-2 pt-5">
        <Button
          size="sm"
          onClick={() =>
            runPlatformAction(() => platform.openFile({ path: best.path }), "open the file")
          }
        >
          Open
        </Button>
        <Button
          size="sm"
          variant="outline"
          onClick={() =>
            runPlatformAction(() => platform.revealFile({ path: best.path }), "reveal the file")
          }
        >
          Reveal
        </Button>
        <Button
          size="sm"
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

function MetaRow({ label, value, title }: { label: string; value: string; title?: string }) {
  return (
    <div className="flex items-baseline justify-between gap-3 border-b border-border-subtle pb-1.5">
      <dt className="font-mono text-[0.64rem] tracking-wide text-muted-foreground uppercase">
        {label}
      </dt>
      <dd className="truncate text-right font-semibold" title={title}>
        {value}
      </dd>
    </div>
  );
}
