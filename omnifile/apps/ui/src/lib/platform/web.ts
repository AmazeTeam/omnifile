import type {
  FileReference,
  NotificationRequest,
  PlatformAdapter,
  PlatformCapabilities,
  SelectedSource,
} from "./types";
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

  getAssetUrl(_reference: FileReference): string | null {
    // No filesystem to read from a browser tab -- callers fall back to the
    // file-type icon rather than a broken <img>. Not a NotSupportedError:
    // this is a "no thumbnail available" answer, not a failed action.
    return null;
  },

  async notify(request: NotificationRequest): Promise<boolean> {
    // Unlike the other methods here, this one is genuinely implementable in a
    // browser: the Notification API needs no Drive integration. Not a
    // NotSupportedError -- a denied permission is a legitimate "no", not a
    // missing feature.
    try {
      if (typeof Notification === "undefined") return false;

      let permission = Notification.permission;
      if (permission === "default") permission = await Notification.requestPermission();
      if (permission !== "granted") return false;

      new Notification(request.title, { body: request.body });
      return true;
    } catch {
      return false;
    }
  },

  getPlatformCapabilities(): PlatformCapabilities {
    return {
      environment: "web",
      canSelectFolder: false,
      canOpenFile: false,
      canRevealFile: false,
      canNotify: typeof Notification !== "undefined",
    };
  },
};
