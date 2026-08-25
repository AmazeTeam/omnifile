import { act, renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { useAttachmentsStore } from "@/features/ask/state/attachments-store";
import { platform } from "@/lib/platform";
import type { FileDropEvent } from "@/lib/platform";
import { useFileDropZone } from "./use-file-drop-zone";

vi.mock("@/lib/platform", () => ({
  platform: {
    onFilesDropped: vi.fn(),
    getPlatformCapabilities: vi.fn(),
  },
}));

const mockedOnFilesDropped = vi.mocked(platform.onFilesDropped);
const mockedGetCapabilities = vi.mocked(platform.getPlatformCapabilities);

describe("useFileDropZone", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
    mockedOnFilesDropped.mockReset();
    mockedGetCapabilities.mockReset();
    useAttachmentsStore.setState({ attachments: [] });
    vi.spyOn(useAttachmentsStore.getState(), "addPaths").mockResolvedValue(undefined);
  });

  it("never subscribes when the platform can't drop files (web adapter)", () => {
    mockedGetCapabilities.mockReturnValue({
      environment: "web",
      canSelectFolder: false,
      canOpenFile: false,
      canRevealFile: false,
      canNotify: false,
      canDropFiles: false,
    });

    renderHook(() => useFileDropZone());

    expect(mockedOnFilesDropped).not.toHaveBeenCalled();
  });

  it("a drop event adds the dropped paths as attachments via the shared store action", async () => {
    let capturedHandler: ((event: FileDropEvent) => void) | null = null;
    mockedGetCapabilities.mockReturnValue({
      environment: "tauri",
      canSelectFolder: true,
      canOpenFile: true,
      canRevealFile: true,
      canNotify: true,
      canDropFiles: true,
    });
    mockedOnFilesDropped.mockImplementation(async (handler) => {
      capturedHandler = handler;
      return () => {};
    });

    const { result } = renderHook(() => useFileDropZone());
    await waitFor(() => expect(capturedHandler).not.toBeNull());

    act(() => {
      capturedHandler!({ type: "drop", paths: ["C:\\docs\\report.pdf", "C:\\docs\\folder"] });
    });

    expect(result.current.isDragOver).toBe(false);
    expect(useAttachmentsStore.getState().addPaths).toHaveBeenCalledWith([
      "C:\\docs\\report.pdf",
      "C:\\docs\\folder",
    ]);
  });

  it("enter/leave toggle isDragOver without touching the attachments store", async () => {
    let capturedHandler: ((event: FileDropEvent) => void) | null = null;
    mockedGetCapabilities.mockReturnValue({
      environment: "tauri",
      canSelectFolder: true,
      canOpenFile: true,
      canRevealFile: true,
      canNotify: true,
      canDropFiles: true,
    });
    mockedOnFilesDropped.mockImplementation(async (handler) => {
      capturedHandler = handler;
      return () => {};
    });

    const { result } = renderHook(() => useFileDropZone());
    await waitFor(() => expect(capturedHandler).not.toBeNull());

    act(() => capturedHandler!({ type: "enter", paths: ["C:\\docs\\report.pdf"] }));
    expect(result.current.isDragOver).toBe(true);

    act(() => capturedHandler!({ type: "leave" }));
    expect(result.current.isDragOver).toBe(false);

    expect(useAttachmentsStore.getState().addPaths).not.toHaveBeenCalled();
  });

  it("unsubscribes on unmount", async () => {
    const unlisten = vi.fn();
    mockedGetCapabilities.mockReturnValue({
      environment: "tauri",
      canSelectFolder: true,
      canOpenFile: true,
      canRevealFile: true,
      canNotify: true,
      canDropFiles: true,
    });
    mockedOnFilesDropped.mockResolvedValue(unlisten);

    const { unmount } = renderHook(() => useFileDropZone());
    await waitFor(() => expect(mockedOnFilesDropped).toHaveBeenCalled());
    unmount();

    await waitFor(() => expect(unlisten).toHaveBeenCalled());
  });
});
