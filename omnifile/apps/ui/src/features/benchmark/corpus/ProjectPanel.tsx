import { useState } from "react";
import { FilesIcon, FolderIcon, Trash2Icon } from "lucide-react";
import { toast } from "sonner";

import { StatusBadge } from "@/components/shared/status-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Section } from "@/features/benchmark/components/primitives";
import type { EvalProject } from "@/lib/api/real-corpus-eval";
import { NotSupportedError, platform } from "@/lib/platform";
import { cn } from "@/lib/utils";

const STATUS_TONES = {
  created: "neutral",
  indexed: "brand",
  ready: "brand",
  retrieved: "success",
} as const;

const STATUS_LABELS = {
  created: "Not indexed",
  indexed: "Corpus ready",
  ready: "Queries ready",
  retrieved: "Retrieved",
} as const;

/** Step 1: pick or create an evaluation project (a named corpus). */
export function ProjectPanel({
  projects,
  selectedId,
  onSelect,
  onCreate,
  onDelete,
  busy,
}: {
  projects: EvalProject[];
  selectedId: string | null;
  onSelect: (id: string) => void;
  onCreate: (name: string, paths: string[]) => void;
  onDelete: (id: string) => void;
  busy: boolean;
}) {
  const [name, setName] = useState("");
  const [paths, setPaths] = useState<string[]>([]);

  async function pick(kind: "folder" | "files") {
    try {
      if (kind === "folder") {
        const folder = await platform.selectFolder();
        if (folder) setPaths((p) => [...new Set([...p, folder.path])]);
      } else {
        const files = await platform.selectFiles();
        setPaths((p) => [...new Set([...p, ...files.map((f) => f.path)])]);
      }
    } catch (error) {
      toast.error(
        error instanceof NotSupportedError
          ? "Picking files needs the desktop app."
          : "Couldn't open the picker."
      );
    }
  }

  return (
    <Section
      step={1}
      title="Evaluation corpus"
      description="Files or folders to evaluate retrieval against — indexed into their own database"
    >
      {projects.length > 0 && (
        <div className="mb-4 flex flex-col gap-1.5">
          {projects.map((project) => (
            <div
              key={project.id}
              className={cn(
                "flex items-center gap-3 rounded-md border px-3 py-2 transition-colors duration-fast",
                project.id === selectedId
                  ? "border-primary/50 bg-primary/5"
                  : "border-border/60 hover:bg-muted/40"
              )}
            >
              <button
                type="button"
                onClick={() => onSelect(project.id)}
                disabled={busy}
                className="min-w-0 flex-1 text-left focus-visible:outline-none"
              >
                <span className="block truncate text-sm font-medium text-foreground">
                  {project.name}
                </span>
                <span className="block truncate text-[0.68rem] text-muted-foreground">
                  {project.paths.length} source{project.paths.length === 1 ? "" : "s"}
                  {project.documentCount ? ` · ${project.documentCount} docs` : ""}
                  {project.numQueries ? ` · ${project.numQueries} queries` : ""}
                  {" · "}
                  <code className="font-mono">{project.dbName}</code>
                </span>
              </button>
              <StatusBadge tone={STATUS_TONES[project.status] ?? "neutral"}>
                {STATUS_LABELS[project.status] ?? project.status}
              </StatusBadge>
              <Button
                size="icon-sm"
                variant="ghost"
                aria-label={`Delete ${project.name}`}
                disabled={busy}
                onClick={() => onDelete(project.id)}
              >
                <Trash2Icon aria-hidden="true" />
              </Button>
            </div>
          ))}
        </div>
      )}

      <div className="rounded-md border border-dashed border-border/60 p-3">
        <p className="mb-2 text-xs font-medium text-foreground">New evaluation</p>
        <div className="flex flex-col gap-2">
          <div className="flex flex-col gap-1">
            <Label htmlFor="eval-name" className="text-xs text-muted-foreground">
              Name
            </Label>
            <Input
              id="eval-name"
              value={name}
              disabled={busy}
              placeholder="e.g. Support docs · March"
              onChange={(e) => setName(e.target.value)}
              className="h-8"
            />
          </div>

          <div className="flex flex-wrap gap-2">
            <Button size="sm" variant="outline" onClick={() => pick("folder")} disabled={busy}>
              <FolderIcon aria-hidden="true" />
              Add folder
            </Button>
            <Button size="sm" variant="outline" onClick={() => pick("files")} disabled={busy}>
              <FilesIcon aria-hidden="true" />
              Add files
            </Button>
          </div>

          {paths.length > 0 && (
            <ul className="flex flex-col gap-0.5">
              {paths.map((path) => (
                <li
                  key={path}
                  className="flex items-center justify-between gap-2 rounded bg-muted/40 px-2 py-1"
                >
                  <code className="truncate font-mono text-[0.68rem] text-muted-foreground">
                    {path}
                  </code>
                  <button
                    type="button"
                    className="text-[0.68rem] text-muted-foreground hover:text-destructive"
                    onClick={() => setPaths((p) => p.filter((x) => x !== path))}
                  >
                    Remove
                  </button>
                </li>
              ))}
            </ul>
          )}

          <Button
            size="sm"
            disabled={busy || paths.length === 0 || !name.trim()}
            onClick={() => {
              onCreate(name.trim(), paths);
              setName("");
              setPaths([]);
            }}
            className="self-start"
          >
            Create evaluation
          </Button>
        </div>
      </div>
    </Section>
  );
}
