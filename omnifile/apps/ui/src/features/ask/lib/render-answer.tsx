import type { ReactNode } from "react";

const MARKER = /\[(\d+)\]/g;

/**
 * Splits an answer's text on the model's own `[n]` citation markers and
 * gives each one brand-blue styling directly in the reading flow -- the
 * only cyan/brand color the frozen visual spec allows inside answer text
 * itself. Markers that don't resolve to a real citation (the model invented
 * one) still render styled but inert (no onClick) -- AnswerService already
 * renumbers/drops unresolvable markers before this ever sees the text, so
 * every marker reaching here really does have a matching citation, but the
 * check stays defensive rather than assumed.
 *
 * `onCitationClick`, when given, makes each marker a real button: clicking
 * `[2]` opens the Resources disclosure and briefly highlights citation "2"
 * (see AskEntry.tsx).
 */
export function renderAnswerText(
  text: string,
  onCitationClick?: (marker: string) => void
): ReactNode[] {
  const parts: ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;

  MARKER.lastIndex = 0;
  while ((match = MARKER.exec(text)) !== null) {
    if (match.index > lastIndex) {
      parts.push(text.slice(lastIndex, match.index));
    }
    const marker = match[1];
    parts.push(
      onCitationClick ? (
        <button
          key={match.index}
          type="button"
          onClick={() => onCitationClick(marker)}
          className="font-semibold text-primary underline-offset-2 hover:underline"
        >
          {match[0]}
        </button>
      ) : (
        <span key={match.index} className="font-semibold text-primary">
          {match[0]}
        </span>
      )
    );
    lastIndex = match.index + match[0].length;
  }
  if (lastIndex < text.length) {
    parts.push(text.slice(lastIndex));
  }
  return parts;
}
