import { afterEach, describe, expect, it, vi } from "vitest";

import { realAsk } from "./real-ask";

/** Builds a fetch Response whose body streams the given SSE frames. */
function sseResponse(frames: string[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      const encoder = new TextEncoder();
      for (const frame of frames) controller.enqueue(encoder.encode(frame));
      controller.close();
    },
  });
  return new Response(body, { status: 200 });
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("realAsk", () => {
  it("resolves with an empty warnings array when the backend's done frame omits it", async () => {
    // Reproduces the crash a mismatched/older backend process caused: a
    // `done` frame shaped like the answer schema before `warnings` existed.
    // AskEntry does `turn.warnings.length` unconditionally once status is
    // "done" -- an undefined `warnings` here used to throw "Cannot read
    // properties of undefined (reading 'length')" and crash the whole page.
    const doneFrame =
      'event: done\ndata: {"text":"answer","citations":[],"finishReason":"stop"}\n\n';
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse([doneFrame])));

    const streamed = await realAsk("question", { chatId: "chat-1" });
    for await (const _ of streamed.events) void _; // drain
    const answer = await streamed.answer;

    expect(answer.warnings).toEqual([]);
    expect(answer.citations).toEqual([]);
    expect(answer.text).toBe("answer");
  });

  it("passes through warnings when the backend does send them", async () => {
    const doneFrame =
      'event: done\ndata: {"text":"answer","citations":[],"finishReason":"stop","warnings":["a source flagged instruction-like text"]}\n\n';
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse([doneFrame])));

    const streamed = await realAsk("question", { chatId: "chat-1" });
    for await (const _ of streamed.events) void _; // drain
    const answer = await streamed.answer;

    expect(answer.warnings).toEqual(["a source flagged instruction-like text"]);
  });

  it("parses tool_call and tool_result frames as live events, in order, before the delta", async () => {
    const frames = [
      'event: tool_call\ndata: {"callId":"c1","name":"search","arguments":{"query":"invoices"}}\n\n',
      'event: tool_result\ndata: {"callId":"c1","name":"search","summary":"Found 2 results"}\n\n',
      'event: delta\ndata: {"text":"The "}\n\n',
      'event: delta\ndata: {"text":"answer."}\n\n',
      'event: done\ndata: {"text":"The answer.","citations":[],"finishReason":"stop"}\n\n',
    ];
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(sseResponse(frames)));

    const streamed = await realAsk("question", { chatId: "chat-1" });
    const events = [];
    for await (const event of streamed.events) events.push(event);

    expect(events).toEqual([
      { kind: "toolCall", callId: "c1", name: "search", arguments: { query: "invoices" } },
      { kind: "toolResult", callId: "c1", name: "search", summary: "Found 2 results" },
      { kind: "delta", text: "The " },
      { kind: "delta", text: "answer." },
    ]);
  });
});
