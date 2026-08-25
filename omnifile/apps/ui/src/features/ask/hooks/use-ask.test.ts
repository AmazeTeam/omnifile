import { act, renderHook } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { apiClient } from "@/lib/api";
import { useAskSessionStore } from "@/features/ask/state/ask-store";
import { useAttachmentsStore } from "@/features/ask/state/attachments-store";
import { useChatsStore } from "@/features/ask/state/chats-store";
import { useAsk } from "./use-ask";

function fakeStreamedAnswer() {
  return {
    events: (async function* () {})(),
    answer: Promise.resolve({
      text: "answer",
      citations: [],
      finishReason: "stop" as const,
      warnings: [],
    }),
  };
}

describe("useAsk -- scopeJobIds derivation", () => {
  beforeEach(() => {
    useChatsStore.setState({ chats: [], activeChatId: null });
    useAskSessionStore.setState({ turnsByChat: {} });
    useAttachmentsStore.setState({ attachments: [] });
    vi.restoreAllMocks();
  });

  it("sends no scopeJobIds at all when nothing is attached (genuinely unscoped) -- and never calls resolveScope", async () => {
    const askSpy = vi.spyOn(apiClient, "ask").mockResolvedValue(fakeStreamedAnswer());
    const resolveSpy = vi.spyOn(apiClient, "resolveScope");
    const { result } = renderHook(() => useAsk());

    await act(async () => {
      await result.current.submit("anything");
    });

    expect(askSpy).toHaveBeenCalledWith(
      "anything",
      expect.objectContaining({ scopeJobIds: undefined })
    );
    expect(resolveSpy).not.toHaveBeenCalled();
  });

  it("re-resolves attachments fresh right before sending, rather than trusting each chip's cached jobIds", async () => {
    // Regression guard for a real bug, found live: a chip's cached jobIds
    // is only ever written at attach time or when indexAttachment
    // finishes, so it can go stale if the file is later re-indexed,
    // removed, or the index otherwise changes -- a "ready"-looking chip
    // then silently sends a job_id that matches nothing, producing a
    // confusing "the attached file doesn't contain enough information"
    // refusal for a file that, resolved fresh, is perfectly fine.
    useAttachmentsStore.setState({
      attachments: [
        { id: "a1", path: "C:\\a.pdf", name: "a.pdf", isFolder: false, status: "resolved", jobIds: ["stale-job-id"], docCount: 1 },
      ],
    });
    const askSpy = vi.spyOn(apiClient, "ask").mockResolvedValue(fakeStreamedAnswer());
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\a.pdf", name: "a.pdf", isFolder: false, jobIds: ["fresh-job-id"], docCount: 1 },
    ]);
    const { result } = renderHook(() => useAsk());

    await act(async () => {
      await result.current.submit("anything");
    });

    expect(askSpy).toHaveBeenCalledWith(
      "anything",
      expect.objectContaining({ scopeJobIds: ["fresh-job-id"] })
    );
  });

  it("sends a real empty array -- NOT undefined -- when every attachment is unindexed", async () => {
    // Regression guard for a real bug: collapsing this to `undefined` made
    // Ask silently search the whole index and answer from documents the
    // user never attached, despite having explicitly attached something.
    useAttachmentsStore.setState({
      attachments: [
        { id: "a1", path: "C:\\unindexed-folder", name: "unindexed-folder", isFolder: true, status: "resolved", jobIds: [], docCount: 0 },
      ],
    });
    const askSpy = vi.spyOn(apiClient, "ask").mockResolvedValue(fakeStreamedAnswer());
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\unindexed-folder", name: "unindexed-folder", isFolder: true, jobIds: [], docCount: 0 },
    ]);
    const { result } = renderHook(() => useAsk());

    await act(async () => {
      await result.current.submit("anything");
    });

    expect(askSpy).toHaveBeenCalledWith("anything", expect.objectContaining({ scopeJobIds: [] }));
  });

  it("mixed indexed + unindexed attachments still send only the real job_ids, as a non-empty scope", async () => {
    useAttachmentsStore.setState({
      attachments: [
        { id: "a1", path: "C:\\indexed.pdf", name: "indexed.pdf", isFolder: false, status: "resolved", jobIds: ["job-1"], docCount: 1 },
        { id: "a2", path: "C:\\unindexed.pdf", name: "unindexed.pdf", isFolder: false, status: "resolved", jobIds: [], docCount: 0 },
      ],
    });
    const askSpy = vi.spyOn(apiClient, "ask").mockResolvedValue(fakeStreamedAnswer());
    vi.spyOn(apiClient, "resolveScope").mockResolvedValue([
      { path: "C:\\indexed.pdf", name: "indexed.pdf", isFolder: false, jobIds: ["job-1"], docCount: 1 },
      { path: "C:\\unindexed.pdf", name: "unindexed.pdf", isFolder: false, jobIds: [], docCount: 0 },
    ]);
    const { result } = renderHook(() => useAsk());

    await act(async () => {
      await result.current.submit("anything");
    });

    expect(askSpy).toHaveBeenCalledWith("anything", expect.objectContaining({ scopeJobIds: ["job-1"] }));
  });

  it("fails closed (empty scope, never the stale cached job_id) when the fresh re-resolve itself fails", async () => {
    useAttachmentsStore.setState({
      attachments: [
        { id: "a1", path: "C:\\a.pdf", name: "a.pdf", isFolder: false, status: "resolved", jobIds: ["stale-job-id"], docCount: 1 },
      ],
    });
    const askSpy = vi.spyOn(apiClient, "ask").mockResolvedValue(fakeStreamedAnswer());
    vi.spyOn(apiClient, "resolveScope").mockRejectedValue(new Error("network down"));
    const { result } = renderHook(() => useAsk());

    await act(async () => {
      await result.current.submit("anything");
    });

    expect(askSpy).toHaveBeenCalledWith("anything", expect.objectContaining({ scopeJobIds: [] }));
  });
});
