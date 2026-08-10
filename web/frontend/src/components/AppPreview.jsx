import { FileText, Folder, House, MessagesSquare, Search, Settings2 } from "lucide-react";

/**
 * A live rendering of OmniFile's Ask surface, built from the same design
 * tokens the desktop app uses.
 *
 * Why rendered rather than a screenshot: there is no public build yet, so no
 * release screenshots exist, and shooting a development window would put
 * whatever happened to be on the developer's screen into a public page. This
 * is drawn in HTML instead — it stays sharp at any density, adapts to the
 * visitor's theme the way the real app does, and cannot leak anything.
 *
 * What it shows is the product's real behaviour, not an aspiration: the
 * navigation is the app's actual five destinations, and the answer carries the
 * bracketed citation markers that AnswerService really emits, resolved back to
 * real files from this repository's own docs/ folder. Nothing here claims a
 * capability the code does not have.
 */

const NAV = [
  { icon: House, label: "Home" },
  { icon: Search, label: "Search" },
  { icon: MessagesSquare, label: "Ask", active: true },
  { icon: Folder, label: "Library" },
];

const SOURCES = [
  { marker: "1", file: "retrieval.md", page: 4 },
  { marker: "2", file: "1.SYSTEM.md", page: 12 },
];

export function AppPreview({ className = "" }) {
  return (
    <div
      className={`flex h-full min-h-0 overflow-hidden text-[0.8125rem] ${className}`}
      aria-label="OmniFile answering a question, with citations"
      role="img"
    >
      {/* Nav rail — the app renders this as a slightly sunken surface */}
      <nav className="hidden w-[168px] shrink-0 flex-col gap-0.5 border-r border-border bg-surface-sunken p-2.5 sm:flex">
        <div className="mb-3 px-2 pt-1.5 text-[0.68rem] font-semibold tracking-[0.12em] text-text-tertiary uppercase">
          OmniFile
        </div>
        {NAV.map(({ icon: Icon, label, active }) => (
          <div
            key={label}
            className={
              "flex items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-[7px] " +
              (active
                ? "bg-surface font-medium text-foreground shadow-[var(--shadow-xs)]"
                : "text-text-secondary")
            }
          >
            <Icon className="size-[15px] shrink-0" strokeWidth={1.75} />
            {label}
          </div>
        ))}
        <div className="mt-auto flex items-center gap-2.5 rounded-[var(--radius-sm)] px-2.5 py-[7px] text-text-secondary">
          <Settings2 className="size-[15px] shrink-0" strokeWidth={1.75} />
          Settings
        </div>
      </nav>

      {/* Conversation */}
      <div className="flex min-w-0 flex-1 flex-col bg-surface">
        <div className="flex items-center gap-2 border-b border-border-subtle px-5 py-2.5 text-[0.72rem] text-text-tertiary">
          <MessagesSquare className="size-3.5" strokeWidth={1.75} />
          Ask
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-hidden px-5 py-4">
          <div className="flex justify-end">
            <div className="max-w-[85%] rounded-[var(--radius-lg)] rounded-br-[var(--radius-xs)] bg-primary px-3.5 py-2 text-primary-foreground">
              How does hybrid retrieval combine the two searches?
            </div>
          </div>

          <div className="max-w-[92%] space-y-3">
            <p className="leading-relaxed text-foreground">
              Both retrievers run on every query and their results are merged with Reciprocal
              Rank Fusion, which scores each passage by its <em>position</em> in each ranking
              rather than by the raw score
              <Marker n="1" />. That matters because cosine similarity and BM25 are not on a
              comparable scale, so the two numbers cannot simply be added
              <Marker n="2" />.
            </p>

            <div className="flex flex-wrap items-center gap-1.5 pt-0.5">
              <span className="text-[0.7rem] text-text-tertiary">Sources</span>
              {SOURCES.map((s) => (
                <span
                  key={s.marker}
                  className="inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] border border-border bg-surface-sunken px-2 py-1 text-[0.72rem] text-text-secondary"
                >
                  <FileText className="size-3 shrink-0" strokeWidth={1.75} />
                  <span className="font-medium text-foreground">{s.file}</span>
                  <span className="text-text-tertiary">p.{s.page}</span>
                </span>
              ))}
            </div>
          </div>
        </div>

        <div className="border-t border-border-subtle p-3">
          <div className="flex items-center gap-2 rounded-[var(--radius-md)] border border-border bg-surface-sunken px-3 py-2 text-text-tertiary">
            <MessagesSquare className="size-3.5 shrink-0" strokeWidth={1.75} />
            Ask about your documents…
          </div>
        </div>
      </div>
    </div>
  );
}

/** The bracketed marker the answering layer really emits, e.g. "[1]". */
function Marker({ n }) {
  return (
    <sup className="ml-0.5 inline-flex align-super">
      <span className="rounded-[3px] bg-[color-mix(in_oklch,var(--primary)_16%,transparent)] px-1 text-[0.62rem] leading-[1.35] font-semibold text-primary">
        {n}
      </span>
    </sup>
  );
}
