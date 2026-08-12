import { describe, expect, it } from "vitest";

import { groupResultsByFile } from "./group-results";
import type { SearchResult } from "@/lib/api/types";

function chunk(overrides: Partial<SearchResult>): SearchResult {
  return {
    vectorId: 1,
    jobId: "job_1",
    chunkIndex: 0,
    text: "text",
    score: 0.5,
    relevance: 0.62,
    rank: 1,
    sources: ["dense"],
    path: "C:\\file.pdf",
    sourceKind: "text",
    imageIndex: -1,
    ...overrides,
  };
}

describe("groupResultsByFile", () => {
  it("keeps distinct files as separate groups, in first-seen (rank) order", () => {
    const results = [
      chunk({ vectorId: 1, jobId: "a", rank: 1, path: "A.pdf" }),
      chunk({ vectorId: 2, jobId: "b", rank: 2, path: "B.pdf" }),
    ];

    const groups = groupResultsByFile(results);

    expect(groups.map((g) => g.jobId)).toEqual(["a", "b"]);
    expect(groups[0].chunks).toHaveLength(1);
  });

  it("collapses multiple chunks from the same file into one group", () => {
    const results = [
      chunk({ vectorId: 1, jobId: "a", chunkIndex: 3, rank: 1 }),
      chunk({ vectorId: 2, jobId: "b", chunkIndex: 0, rank: 2 }),
      chunk({ vectorId: 3, jobId: "a", chunkIndex: 7, rank: 3 }),
    ];

    const groups = groupResultsByFile(results);

    expect(groups).toHaveLength(2);
    const groupA = groups.find((g) => g.jobId === "a")!;
    expect(groupA.chunks.map((c) => c.vectorId)).toEqual([1, 3]);
    // The group's "best" is the first (highest-ranked) chunk seen for that file.
    expect(groupA.best.vectorId).toBe(1);
  });

  it("returns an empty list for no results", () => {
    expect(groupResultsByFile([])).toEqual([]);
  });
});
