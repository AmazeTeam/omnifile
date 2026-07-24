import type { FileReference, PlatformAdapter, PlatformCapabilities, SelectedSource } from "./types";
import { NotSupportedError } from "./types";

/**
 * Placeholder for a browser-hosted deployment (e.g. a Google Drive-backed
 * demo). No such deployment is committed to yet -- see the framework
 * discussion this scaffold follows from -- so this refuses cleanly instead
 * of guessing at a Drive Picker / File System Access API integration no one
 * has designed. When that work starts, only this file changes: replace each
 * method below, the contract in ./types.ts stays put.
 */
export const webPlatform: PlatformAdapter = {
  async selectFolder(): Promise<SelectedSource | null> {
    throw new NotSupportedError(
      "selectFolder",
      "Folder selection on the web requires a Google Drive picker integration, not yet built."
    );
  },

  async openFile(_reference: FileReference): Promise<void> {
    throw new NotSupportedError(
      "openFile",
      "Opening a file requires a browser-based preview or a Drive deep link, not yet built."
    );
  },

  async revealFile(_reference: FileReference): Promise<void> {
    throw new NotSupportedError(
      "revealFile",
      "There is no OS file system to reveal a file in from a browser tab."
    );
  },

  getPlatformCapabilities(): PlatformCapabilities {
    return {
      environment: "web",
      canSelectFolder: false,
      canOpenFile: false,
      canRevealFile: false,
    };
  },
};
