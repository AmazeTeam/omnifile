import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { ReactNode } from "react";

import { apiClient } from "./index";
import { useBackendHealth } from "./use-backend-health";

function wrapper({ children }: { children: ReactNode }) {
  const client = new QueryClient();
  return <QueryClientProvider client={client}>{children}</QueryClientProvider>;
}

describe("useBackendHealth", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("polls every second while unreachable, then stops once reachable", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    let calls = 0;
    vi.spyOn(apiClient, "getBackendHealth").mockImplementation(async () => {
      calls += 1;
      // Unreachable for the first two calls, reachable from the third on --
      // mirrors a backend that comes up mid-poll.
      return { reachable: calls >= 3 };
    });

    const { result } = renderHook(() => useBackendHealth(), { wrapper });

    await waitFor(() => expect(result.current.data?.reachable).toBe(false));
    expect(calls).toBe(1);

    await vi.advanceTimersByTimeAsync(1_000);
    await waitFor(() => expect(calls).toBe(2));

    await vi.advanceTimersByTimeAsync(1_000);
    await waitFor(() => expect(result.current.data?.reachable).toBe(true));
    expect(calls).toBe(3);

    // Reachable now -- refetchInterval should stop firing (returns false),
    // so no new calls happen even after several more seconds pass.
    await vi.advanceTimersByTimeAsync(5_000);
    expect(calls).toBe(3);

    vi.useRealTimers();
  });
});
