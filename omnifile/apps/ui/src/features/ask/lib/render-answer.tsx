import type { ReactNode } from "react";

const MARKER = /\[(\d+)\]/g;

/**
 * Splits an answer's text on the model's own `[n]` citation markers and
 * gives each one brand-blue styling directly in the reading flow -- the
 * only cyan/brand color the frozen visual spec allows inside answer text
 * itself. Markers that don't resolve to a real citation (the model invented
 * one) still render styled; AnswerService already drops unresolvable
 * markers from `citations`, so this is purely cosmetic, never a lookup.
 */
export function renderAnswerText(text: string): ReactNode[] {
  const parts: ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  MARKER.lastIndex = 0;
  while ((match = MARKER.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    parts.push(
      <span key={match.index} className="font-semibold text-primary">
        {match[0]}
      </span>
    );
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts;
}
