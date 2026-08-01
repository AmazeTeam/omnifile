import { InfoIcon } from "lucide-react";

/**
 * Static context for new users -- no interactive elements, so it can't
 * imply functionality that doesn't exist (the "Suggested Questions" panel
 * from the reference mock was dropped for exactly that reason: no backend
 * generates suggestions today).
 */
export function AskAboutCard() {
  return (
    <div className="rounded-lg border border-border/60 bg-card p-4">
      <div className="mb-2 flex items-center gap-2">
        <InfoIcon className="size-4 text-primary" aria-hidden="true" />
        <h2 className="text-xs font-semibold tracking-wide text-foreground uppercase">
          About OmniFile Ask
        </h2>
      </div>
      <p className="text-xs leading-relaxed text-muted-foreground">
        Ask questions about your indexed documents. OmniFile finds the relevant passages and
        generates an answer with citations back to the source.
      </p>
    </div>
  );
}
