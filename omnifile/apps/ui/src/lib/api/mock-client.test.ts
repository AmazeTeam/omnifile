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

  it("streams ask() text deltas and resolves a final answer with citations", async () => {
    const client = createMockClient();
    const { events, answer } = await client.ask("When do vendor contracts need review?", {
      chatId: "chat-1",
    });

    let streamed = "";
    for await (const event of events) {
      if (event.kind === "delta") streamed += event.text;
    }

    const finalAnswer = await answer;
    expect(streamed).toBe(finalAnswer.text);
    expect(finalAnswer.citations.length).toBeGreaterThan(0);
  });

  it("streams a tool call and its result before the answer text", async () => {
    const client = createMockClient();
    const { events } = await client.ask("When do vendor contracts need review?", {
      chatId: "chat-1",
    });

    const kinds: string[] = [];
    for await (const event of events) kinds.push(event.kind);

    const firstDelta = kinds.indexOf("delta");
    expect(kinds.indexOf("toolCall")).toBeGreaterThanOrEqual(0);
    expect(kinds.indexOf("toolResult")).toBeGreaterThan(kinds.indexOf("toolCall"));
    expect(firstDelta).toBeGreaterThan(kinds.indexOf("toolResult"));
  });
});
