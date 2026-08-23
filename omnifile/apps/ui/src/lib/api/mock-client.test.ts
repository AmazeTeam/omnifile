import { describe, expect, it } from "vitest";

import { createMockClient } from "./mock-client";
import { BACKEND_UNAVAILABLE, NO_SEARCH_RESULTS } from "./fixtures";

describe("createMockClient", () => {
  it("resolves the default (happy-path) fixtures", async () => {
    const client = createMockClient();

    const health = await client.getBackendHealth();
    expect(health.reachable).toBe(true);

    const results = await client.search("vendor renewal");
    expect(results.length).toBeGreaterThan(0);

    const filters = await client.getSearchFilters();
    expect(filters.filters.length).toBeGreaterThan(0);
    expect(filters.filters.some((f) => f.field === "extension")).toBe(true);
  });

  it("honors overrides so a screen can force a scenario", async () => {
    const client = createMockClient({
      getBackendHealth: async () => BACKEND_UNAVAILABLE,
      search: async () => NO_SEARCH_RESULTS,
    });

    expect((await client.getBackendHealth()).reachable).toBe(false);
    expect(await client.search("anything")).toEqual([]);
  });

  it("streams ask() deltas and resolves a final answer with citations", async () => {
    const client = createMockClient();
    const { deltas, answer } = await client.ask("When do vendor contracts need review?", {
      chatId: "chat-1",
    });

    let streamed = "";
    for await (const delta of deltas) {
      streamed += delta.text;
    }

    const finalAnswer = await answer;
    expect(streamed).toBe(finalAnswer.text);
    expect(finalAnswer.citations.length).toBeGreaterThan(0);
  });
});
