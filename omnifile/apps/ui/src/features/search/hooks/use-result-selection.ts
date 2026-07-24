import { useState } from "react";

/**
 * Roving selection over the results list, decoupled from DOM focus (which
 * stays on the search input throughout -- see docs/DESIGN_PRINCIPLES.md,
 * "keyboard model"). Resets to the top result whenever `resultsKey`
 * changes (a new query), and clamps rather than resets when only the
 * count shrinks for other reasons -- never left pointing at a
 * now-invalid index (the UX doc's "stale selection" state).
 *
 * Uses React's "adjust state during render" pattern (see react.dev,
 * "Storing information from previous renders") instead of an effect +
 * setState -- resetting via an effect adds an extra, visible render
 * pass; doing it synchronously during render does not.
 */
export function useResultSelection(resultsKey: string, itemCount: number) {
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [prevResultsKey, setPrevResultsKey] = useState(resultsKey);

  if (resultsKey !== prevResultsKey) {
    setPrevResultsKey(resultsKey);
    setSelectedIndex(0);
  } else {
    const maxIndex = Math.max(0, itemCount - 1);
    if (selectedIndex > maxIndex) setSelectedIndex(maxIndex);
  }

  function moveSelection(delta: number) {
    setSelectedIndex((current) => {
      if (itemCount === 0) return 0;
      // Clamp, don't wrap -- wrapping in a long list is disorienting.
      return Math.max(0, Math.min(itemCount - 1, current + delta));
    });
  }

  return { selectedIndex, setSelectedIndex, moveSelection };
}
