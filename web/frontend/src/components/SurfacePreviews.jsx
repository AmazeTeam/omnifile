import { ArrowRight, FileText, FolderTree, Highlighter, Undo2 } from "lucide-react";

/**
 * Two more of the product's surfaces, drawn the same way as AppPreview and for
 * the same reason (see that file). Content is real: the file names come from
 * this repository's own docs/, and the organiser's folder names are the kind
 * the agent actually produces — topic names from stored summaries, never
 * "PDF files".
 */

export function SearchPreview() {
  const hits = [
    {
      file: "retrieval.md",
      page: 4,
      text: "Ranks are used instead of raw scores because cosine similarity and BM25 are not on a comparable scale.",
      match: "hybrid",
    },
    {
      file: "indexing_mechanism.md",
      page: 9,
      text: "Each document moves through explicit states in a queue, so a crash resumes rather than restarting.",
      match: "queue",
    },
    {
      file: "2.DECISIONS.md",
      page: 3,
      text: "The vector store is pgvector, keeping embeddings beside the metadata in one database.",
      match: "pgvector",
    },
  ];

  return (
    <div className="flex h-full flex-col bg-surface text-[0.8125rem]">
      <div className="border-b border-border-subtle p-3">
        <div className="flex items-center gap-2 rounded-[var(--radius-md)] border border-border bg-surface-sunken px-3 py-2">
          <span className="text-foreground">how does retrieval merge results</span>
          <span className="ml-auto rounded-[var(--radius-xs)] bg-surface px-1.5 py-0.5 font-mono text-[0.65rem] text-text-tertiary">
            hybrid
          </span>
        </div>
      </div>
      <ul className="min-h-0 flex-1 divide-y divide-[var(--border-subtle)] overflow-hidden">
        {hits.map((h, i) => (
          <li
            key={h.file}
            className={`px-4 py-3 ${i === 0 ? "border-l-2 border-l-primary bg-surface-sunken" : ""}`}
          >
            <div className="flex items-center gap-2">
              <FileText className="size-3.5 shrink-0 text-text-tertiary" strokeWidth={1.75} />
              <span className="font-medium text-foreground">{h.file}</span>
              <span className="text-[0.72rem] text-text-tertiary">page {h.page}</span>
              <span className="ml-auto rounded-full bg-[color-mix(in_oklch,var(--accent)_15%,transparent)] px-2 py-0.5 text-[0.65rem] font-medium text-accent">
                {h.match}
              </span>
            </div>
            <p className="mt-1.5 line-clamp-2 pl-[22px] leading-relaxed text-text-secondary">
              {h.text}
            </p>
          </li>
        ))}
      </ul>
    </div>
  );
}

export function OrganizePreview() {
  const folders = [
    { name: "Retrieval", files: ["retrieval.md", "retrieval_design.md"] },
    { name: "Indexing", files: ["indexing_mechanism.md", "image_indexing.md"] },
    { name: "Architecture", files: ["1.SYSTEM.md", "2.DECISIONS.md"] },
  ];

  return (
    <div className="flex h-full flex-col bg-surface text-[0.8125rem]">
      <div className="flex items-center gap-2 border-b border-border-subtle px-4 py-2.5">
        <FolderTree className="size-3.5 text-text-tertiary" strokeWidth={1.75} />
        <span className="text-[0.72rem] text-text-tertiary">Proposed organization</span>
        <span className="ml-auto inline-flex items-center gap-1.5 rounded-full border border-border px-2 py-0.5 text-[0.65rem] text-text-secondary">
          nothing moved yet
        </span>
      </div>

      <div className="min-h-0 flex-1 space-y-2 overflow-hidden p-3">
        {folders.map((f) => (
          <div key={f.name} className="rounded-[var(--radius-md)] border border-border p-2.5">
            <div className="flex items-center gap-2">
              <FolderTree className="size-3.5 shrink-0 text-primary" strokeWidth={1.75} />
              <span className="font-medium text-foreground">{f.name}</span>
              <span className="ml-auto font-mono text-[0.65rem] text-text-tertiary uppercase">
                {f.files.length} files
              </span>
            </div>
            <ul className="mt-1.5 space-y-1 border-l border-border pl-3">
              {f.files.map((n) => (
                <li key={n} className="flex items-center gap-1.5 text-text-secondary">
                  <FileText className="size-3 shrink-0 text-text-tertiary" strokeWidth={1.75} />
                  {n}
                </li>
              ))}
            </ul>
          </div>
        ))}
      </div>

      <div className="flex items-center gap-2 border-t border-border-subtle px-3 py-2.5">
        <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] bg-primary px-2.5 py-1.5 text-[0.72rem] font-medium text-primary-foreground">
          Apply
        </span>
        <span className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-border px-2.5 py-1.5 text-[0.72rem] text-text-secondary">
          <Undo2 className="size-3" strokeWidth={2} />
          Undo
        </span>
        <span className="ml-auto text-[0.68rem] text-text-tertiary">reversible</span>
      </div>
    </div>
  );
}

export function CitationPreview() {
  return (
    <div className="flex h-full flex-col bg-surface text-[0.8125rem]">
      <div className="flex items-center gap-2 border-b border-border-subtle px-4 py-2.5">
        <FileText className="size-3.5 text-text-tertiary" strokeWidth={1.75} />
        <span className="font-medium text-foreground">retrieval.md</span>
        <span className="ml-auto text-[0.72rem] text-text-tertiary">page 4 of 11</span>
      </div>

      <div className="min-h-0 flex-1 overflow-hidden bg-surface-sunken p-4">
        <div className="mx-auto h-full max-w-[380px] rounded-[var(--radius-sm)] bg-[var(--color-neutral-0)] p-5 shadow-[var(--shadow-md)] dark:bg-[var(--color-neutral-800)]">
          <div className="space-y-2">
            <div className="h-2 w-2/3 rounded-full bg-[var(--color-neutral-200)] dark:bg-[var(--color-neutral-700)]" />
            <div className="h-1.5 w-full rounded-full bg-[var(--color-neutral-100)] dark:bg-[var(--color-neutral-700)]" />
            <div className="h-1.5 w-11/12 rounded-full bg-[var(--color-neutral-100)] dark:bg-[var(--color-neutral-700)]" />
          </div>
          <p className="mt-4 rounded-[3px] bg-[color-mix(in_oklch,var(--color-warning-500)_38%,transparent)] px-1 py-0.5 leading-relaxed text-[var(--color-neutral-900)] dark:text-[var(--color-neutral-100)]">
            Ranks are used instead of raw scores because cosine similarity and BM25 are not on a
            comparable scale.
          </p>
          <div className="mt-4 space-y-2">
            <div className="h-1.5 w-full rounded-full bg-[var(--color-neutral-100)] dark:bg-[var(--color-neutral-700)]" />
            <div className="h-1.5 w-4/5 rounded-full bg-[var(--color-neutral-100)] dark:bg-[var(--color-neutral-700)]" />
            <div className="h-1.5 w-5/6 rounded-full bg-[var(--color-neutral-100)] dark:bg-[var(--color-neutral-700)]" />
          </div>
        </div>
      </div>

      <div className="flex items-center gap-2 border-t border-border-subtle px-4 py-2.5 text-[0.72rem] text-text-secondary">
        <Highlighter className="size-3.5 text-[var(--color-warning-600)]" strokeWidth={1.75} />
        Opened from citation
        <ArrowRight className="size-3 text-text-tertiary" />
        <span className="text-text-tertiary">passage highlighted</span>
      </div>
    </div>
  );
}
