import { useState } from "react";
import { CheckIcon, PencilIcon, PlusIcon, Trash2Icon, XIcon } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import type { EvalQuery } from "@/lib/api/real-corpus-eval";

/**
 * Step 3: review the generated queries before running anything.
 *
 * Each generated query shows the excerpt it was written from -- that source
 * chunk is also pre-judged relevant, so seeing it is how you tell whether the
 * question is fair before it counts towards a score.
 */
export function QueryReview({
  queries,
  onEdit,
  onDelete,
  onAdd,
  disabled,
}: {
  queries: EvalQuery[];
  onEdit: (queryId: string, text: string) => void;
  onDelete: (queryId: string) => void;
  onAdd: (text: string) => void;
  disabled: boolean;
}) {
  const [editing, setEditing] = useState<string | null>(null);
  const [draft, setDraft] = useState("");
  const [newQuery, setNewQuery] = useState("");

  if (queries.length === 0) {
    return (
      <p className="text-sm text-muted-foreground">
        No queries yet — generate some above, or add one by hand below.
      </p>
    );
  }

  return (
    <div className="flex flex-col gap-2">
      <ul className="flex flex-col gap-1.5">
        {queries.map((query) => {
          const isEditing = editing === query.id;
          return (
            <li key={query.id} className="rounded-md border border-border/60 px-3 py-2">
              {isEditing ? (
                <div className="flex items-center gap-2">
                  <Input
                    value={draft}
                    // Focus is moved deliberately (not via autoFocus, which
                    // fires on mount regardless of intent): the user just
                    // pressed Edit on THIS row, so the caret belongs here.
                    ref={(el) => el?.focus()}
                    onChange={(e) => setDraft(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter") {
                        onEdit(query.id, draft);
                        setEditing(null);
                      }
                      if (e.key === "Escape") setEditing(null);
                    }}
                    className="h-8"
                  />
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label="Save"
                    onClick={() => {
                      onEdit(query.id, draft);
                      setEditing(null);
                    }}
                  >
                    <CheckIcon aria-hidden="true" />
                  </Button>
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label="Cancel"
                    onClick={() => setEditing(null)}
                  >
                    <XIcon aria-hidden="true" />
                  </Button>
                </div>
              ) : (
                <div className="flex items-start gap-2">
                  <span className="mt-0.5 shrink-0 font-mono text-[0.65rem] text-muted-foreground">
                    {query.id}
                  </span>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm text-foreground">{query.query}</p>
                    {query.source_path && (
                      <p className="truncate text-[0.68rem] text-muted-foreground">
                        from {query.source_path.split(/[\\/]/).pop()}
                        {query.tags.includes("generated") && " · generated"}
                      </p>
                    )}
                    {query.source_excerpt && (
                      <details className="mt-1">
                        <summary className="cursor-pointer text-[0.68rem] text-muted-foreground select-none hover:text-foreground">
                          Source excerpt
                        </summary>
                        <p className="mt-1 rounded bg-muted/50 p-2 text-[0.68rem] leading-relaxed text-muted-foreground">
                          {query.source_excerpt}
                        </p>
                      </details>
                    )}
                  </div>
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label="Edit query"
                    disabled={disabled}
                    onClick={() => {
                      setEditing(query.id);
                      setDraft(query.query);
                    }}
                  >
                    <PencilIcon aria-hidden="true" />
                  </Button>
                  <Button
                    size="icon-sm"
                    variant="ghost"
                    aria-label="Delete query"
                    disabled={disabled}
                    onClick={() => onDelete(query.id)}
                  >
                    <Trash2Icon aria-hidden="true" />
                  </Button>
                </div>
              )}
            </li>
          );
        })}
      </ul>

      <div className="flex items-center gap-2">
        <Input
          value={newQuery}
          disabled={disabled}
          placeholder="Add your own query…"
          onChange={(e) => setNewQuery(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && newQuery.trim()) {
              onAdd(newQuery.trim());
              setNewQuery("");
            }
          }}
          className="h-8"
        />
        <Button
          size="sm"
          variant="outline"
          disabled={disabled || !newQuery.trim()}
          onClick={() => {
            onAdd(newQuery.trim());
            setNewQuery("");
          }}
        >
          <PlusIcon aria-hidden="true" />
          Add
        </Button>
      </div>
    </div>
  );
}
