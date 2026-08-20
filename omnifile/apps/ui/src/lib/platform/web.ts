import type {
  FileDropEvent,
  FileReference,
  NotificationRequest,
  PlatformAdapter,
  PlatformCapabilities,
  SaveFileRequest,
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

  async selectFiles(): Promise<SelectedSource[]> {
    throw new NotSupportedError(
      "selectFiles",
      "Picking local files to index requires the desktop app; a browser tab has no path to hand the backend."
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

  async saveFile(request: SaveFileRequest): Promise<boolean> {
    // A blob: URL is same-origin, which is what makes the `download`
    // attribute honoured here -- pointing the same anchor at the backend's
    // cross-origin URL would have it ignored.
    const url = URL.createObjectURL(new Blob([request.contents], { type: request.mimeType }));
    try {
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = request.suggestedName;
      anchor.click();
      return true;
    } finally {
      URL.revokeObjectURL(url);
    }
  },

  async onFilesDropped(_handler: (event: FileDropEvent) => void): Promise<() => void> {
    // A browser drop event hands over File objects, never an absolute
    // filesystem path -- nothing this feature could act on. Registering
    // nothing (rather than throwing) matches getAssetUrl's "gracefully
    // degrade" treatment: callers gate the drop-zone UI on canDropFiles
    // instead of needing a try/catch around this.
    return () => {};
  },

  getPlatformCapabilities(): PlatformCapabilities {
    return {
      environment: "web",
      canSelectFolder: false,
      canOpenFile: false,
      canRevealFile: false,
      canNotify: typeof Notification !== "undefined",
      canDropFiles: false,
    };
  },
};
