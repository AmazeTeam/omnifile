/**
 * Mirrors modules/conversation/domain/titles.py::derive_title exactly (same
 * collapse-whitespace + truncate-with-ellipsis logic) -- used only for the
 * optimistic tray entry use-ask.ts adds before the first message's response
 * comes back with the server's own (authoritative) title. A cosmetic
 * duplication, not a shared-source-of-truth concern: the two are free to
 * drift on an edge case (e.g. unicode width) without anything breaking,
 * since the server's title always wins once it round-trips.
 */
export function deriveChatTitle(question: string, maxLen = 60): string {
  const collapsed = question.split(/\s+/).filter(Boolean).join(" ");
  if (!collapsed) return "New chat";
  if (collapsed.length <= maxLen) return collapsed;
  return collapsed.slice(0, maxLen - 1).trimEnd() + "…";
}
