import * as React from "react";

function escapeRegExp(term: string): string {
  return term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

/**
 * Wraps query terms found in `text` with <mark>. Case-insensitive, matches
 * each whitespace-separated term independently (not the query as a single
 * phrase) so "vendor renewal" highlights both words wherever they appear.
 * Builds a React node tree, not innerHTML -- snippet/document text is
 * untrusted content, never rendered as markup.
 */
export function highlightMatches(text: string, query: string): React.ReactNode {
  const terms = query.trim().split(/\s+/).filter(Boolean).map(escapeRegExp);

  if (terms.length === 0) return text;

  const pattern = new RegExp(`(${terms.join("|")})`, "gi");
  // A single capturing group means String.split keeps captured delimiters
  // in the result, alternating [text, match, text, match, ...] -- odd
  // indices are always matches. Deliberately not re-testing each part
  // against `pattern`: a global regex's `.test()` is stateful (tracks
  // lastIndex across calls), which silently skips matches when called
  // repeatedly in a loop like this.
  const parts = text.split(pattern);

  // Index as key is fine here: `parts` is a fresh, static split of `text`
  // on every call -- never reordered, filtered, or mutated in place.
  return parts.map((part, i) =>
    i % 2 === 1 ? <mark key={i}>{part}</mark> : <React.Fragment key={i}>{part}</React.Fragment>
  );
}
