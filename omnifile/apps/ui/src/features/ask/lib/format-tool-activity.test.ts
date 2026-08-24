import { describe, expect, it } from "vitest";

import { formatToolArguments, groupToolActivity } from "./format-tool-activity";
import type { ToolActivity } from "@/features/ask/state/ask-store";

function activity(overrides: Partial<ToolActivity>): ToolActivity {
  return {
    callId: "c1",
    name: "search",
    status: "done",
    arguments: {},
    ...overrides,
  };
}

describe("groupToolActivity", () => {
  it("keeps a single successful call as its own group", () => {
    const groups = groupToolActivity([
      activity({ callId: "c1", summary: "Found 3 results" }),
    ]);
    expect(groups).toEqual([
      { key: "c1", name: "search", status: "done", arguments: {}, summary: "Found 3 results", attempts: 1 },
    ]);
  });

  it("collapses consecutive empty-result search retries into one row", () => {
    const groups = groupToolActivity([
      activity({ callId: "c1", summary: "No results found" }),
      activity({ callId: "c2", summary: "No results found" }),
      activity({ callId: "c3", status: "running", summary: undefined }),
    ]);

    expect(groups).toHaveLength(1);
    expect(groups[0]).toMatchObject({ key: "c1", attempts: 3, status: "running" });
  });

  it("stops collapsing once a retry actually finds something", () => {
    const groups = groupToolActivity([
      activity({ callId: "c1", summary: "No results found" }),
      activity({ callId: "c2", summary: "No results found" }),
      activity({ callId: "c3", summary: "Found 1 result" }),
    ]);

    expect(groups).toHaveLength(1);
    expect(groups[0]).toMatchObject({ attempts: 3, summary: "Found 1 result" });
  });

  it("does not merge two calls that are simultaneously in flight", () => {
    const groups = groupToolActivity([
      activity({ callId: "c1", status: "running", summary: undefined }),
      activity({ callId: "c2", status: "running", summary: undefined }),
    ]);

    expect(groups).toHaveLength(2);
  });

  it("does not merge across different tools", () => {
    const groups = groupToolActivity([
      activity({ callId: "c1", summary: "No results found" }),
      activity({ callId: "c2", name: "propose_organization", summary: "Proposed 2 folders" }),
    ]);

    expect(groups).toHaveLength(2);
  });

  it("starts a fresh row after a successful search, even if it's followed by an empty one", () => {
    const groups = groupToolActivity([
      activity({ callId: "c1", summary: "Found 1 result" }),
      activity({ callId: "c2", summary: "No results found" }),
    ]);

    expect(groups).toHaveLength(2);
    expect(groups[1]).toMatchObject({ key: "c2", attempts: 1 });
  });
});

describe("formatToolArguments", () => {
  it("drops a blank/whitespace-only query instead of rendering empty quotes", () => {
    expect(formatToolArguments("search", { query: "   " })).toBeNull();
    expect(formatToolArguments("search", { query: "" })).toBeNull();
  });

  it("still renders a real query", () => {
    expect(formatToolArguments("search", { query: "invoices" })).toBe('"invoices"');
  });
});
