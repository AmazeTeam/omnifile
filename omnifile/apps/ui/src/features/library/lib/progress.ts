/** Terminal job statuses -- everything else in `counts` is still in flight. */
const TERMINAL_COUNT_KEYS = ["done", "failed"];

export function completedFrom(counts: Record<string, number>): number {
  return TERMINAL_COUNT_KEYS.reduce((sum, key) => sum + (counts[key] ?? 0), 0);
}

export function totalFrom(counts: Record<string, number>): number {
  return Object.values(counts).reduce((sum, n) => sum + n, 0);
}
