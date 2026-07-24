import { act, renderHook } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { useResultSelection } from "./use-result-selection";

describe("useResultSelection", () => {
  it("starts at the top result", () => {
    const { result } = renderHook(() => useResultSelection("query-a", 3));
    expect(result.current.selectedIndex).toBe(0);
  });

  it("clamps at the list boundaries instead of wrapping", () => {
    const { result } = renderHook(() => useResultSelection("query-a", 3));

    act(() => result.current.moveSelection(-1));
    expect(result.current.selectedIndex).toBe(0); // clamped, not wrapped to 2

    act(() => result.current.moveSelection(1));
    act(() => result.current.moveSelection(1));
    act(() => result.current.moveSelection(1)); // one past the end
    expect(result.current.selectedIndex).toBe(2); // clamped, not wrapped to 0
  });

  it("resets to the top result when the query changes", () => {
    const { result, rerender } = renderHook(({ resultsKey }) => useResultSelection(resultsKey, 5), {
      initialProps: { resultsKey: "query-a" },
    });

    act(() => result.current.moveSelection(2));
    expect(result.current.selectedIndex).toBe(2);

    rerender({ resultsKey: "query-b" });
    expect(result.current.selectedIndex).toBe(0);
  });

  it("clamps (does not reset) when only the item count shrinks", () => {
    const { result, rerender } = renderHook(
      ({ itemCount }) => useResultSelection("query-a", itemCount),
      { initialProps: { itemCount: 5 } }
    );

    act(() => result.current.moveSelection(4)); // selectedIndex -> 4
    expect(result.current.selectedIndex).toBe(4);

    rerender({ itemCount: 2 }); // now-invalid index -- must clamp, not reset
    expect(result.current.selectedIndex).toBe(1);
  });
});
