/**
 * The platform boundary: everything that touches the OS or a remote storage
 * provider directly, rather than the OmniFile API. Feature code should never
 * import Tauri or browser APIs itself -- it depends on this contract, and
 * gets an implementation from `index.ts`. That's what lets a web/Drive
 * deployment exist later without touching feature components (see the
 * framework-decision discussion this scaffold follows from).
 */

export type SourceKind = "local-folder" | "drive-folder";

/** A location the user picked as a knowledge source to index. */
export interface SelectedSource {
  kind: SourceKind;
  /** Local absolute path today; a Drive folder id/URI under the web adapter later. */
  path: string;
  displayName: string;
}

/** A reference to one indexed file, as resolved from a search result or citation. */
export interface FileReference {
  /** Local absolute path today; a Drive file id/URI under the web adapter later. */
  path: string;
}

export interface PlatformCapabilities {
  environment: "tauri" | "web";
  canSelectFolder: boolean;
  canOpenFile: boolean;
  canRevealFile: boolean;
  /** OS-level notifications are deliverable (subject to user permission). */
  canNotify: boolean;
  /** Dropping files/folders from the OS onto the window yields absolute
   * paths (see onFilesDropped) -- false on the web adapter, where a browser
   * drop event exposes File objects with no filesystem path at all. */
  canDropFiles: boolean;
}

/**
 * One step of an OS-level drag-and-drop gesture over the app window.
 * `paths` is only present on `"enter"` and `"drop"` -- the platform reports
 * what's being dragged as soon as it crosses into the window, which is what
 * lets a drop-zone overlay appear on enter rather than waiting for the drop
 * itself. Deliberately excludes a continuous "over" step: the OS reports that
 * on every pointer move while hovering, and nothing here needs it -- `enter`
 * already has everything a caller wants to react to.
 */
export interface FileDropEvent {
  type: "enter" | "leave" | "drop";
  paths?: string[];
}

/** An OS notification for work that finished while the user was elsewhere. */
export interface NotificationRequest {
  title: string;
  body: string;
}

/** A text artifact (export, report) the user wants to keep on disk. */
export interface SaveFileRequest {
  /** Default file name offered in the save dialog. */
  suggestedName: string;
  contents: string;
  /** e.g. "application/json", "text/csv" -- used by the browser adapter. */
  mimeType: string;
}

export interface PlatformAdapter {
  /** Native folder picker. Resolves `null` if the user cancels. */
  selectFolder(): Promise<SelectedSource | null>;
  /** Native multi-file picker, for building a corpus from specific documents.
   * Resolves an empty array if the user cancels. */
  selectFiles(): Promise<SelectedSource[]>;
  /** Open a file with the OS/browser default handler. */
  openFile(reference: FileReference): Promise<void>;
  /** Reveal a file in its containing folder (Explorer/Finder). */
  revealFile(reference: FileReference): Promise<void>;
  /** A URL an <img> can load for a local file, for image-result
   * thumbnails. `null` when the environment can't provide one (e.g. the
   * web adapter, with no filesystem to read) -- callers fall back to the
   * file-type icon, never a broken image or a placeholder box. */
  getAssetUrl(reference: FileReference): string | null;
  /**
   * Best-effort OS notification. Resolves `false` when one could not be shown
   * (permission denied, or the environment has no notification channel) --
   * never throws, because a missed notification must not surface as an error
   * in the task that triggered it. Callers always have the in-app toast as the
   * guaranteed feedback path; this is the extra reach for a backgrounded app.
   */
  notify(request: NotificationRequest): Promise<boolean>;
  /**
   * Write a text artifact to a user-chosen location. Resolves `false` if the
   * user cancelled.
   *
   * This exists because `<a href download>` is not a portable way to save a
   * file: the attribute is ignored cross-origin, and the Tauri webview has no
   * download handler at all, so such a link silently does nothing on desktop.
   * Fetching the bytes and saving them through here works in both environments.
   */
  saveFile(request: SaveFileRequest): Promise<boolean>;
  /**
   * Subscribes to the drag-and-drop lifecycle over the app window -- the
   * drag-and-drop half of Ask's "attach files" feature (selectFiles/
   * selectFolder cover the Browse-button half). Resolves once the listener
   * is registered; call the returned function to unsubscribe. The web
   * adapter never invokes `handler` (see PlatformCapabilities.canDropFiles)
   * but still returns a valid no-op unsubscribe so callers don't need an
   * environment check to use this safely.
   */
  onFilesDropped(handler: (event: FileDropEvent) => void): Promise<() => void>;
  getPlatformCapabilities(): PlatformCapabilities;
}

/**
 * Thrown by an adapter for a capability its environment can't provide yet
 * (e.g. `revealFile` on the web adapter before a Drive integration exists).
 * Distinct from a runtime failure: this is "not built", not "went wrong" --
 * callers should route it to the "unsupported future capability" UI state
 * rather than a generic error state. See lib/api/fixtures.ts.
 */
export class NotSupportedError extends Error {
  readonly capability: string;

  constructor(capability: string, reason: string) {
    super(`${capability} is not supported in this environment: ${reason}`);
    this.name = "NotSupportedError";
    this.capability = capability;
  }
}
