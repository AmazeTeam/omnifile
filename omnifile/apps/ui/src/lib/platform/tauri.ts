import { convertFileSrc } from "@tauri-apps/api/core";
import { getCurrentWebview } from "@tauri-apps/api/webview";
import { open, save } from "@tauri-apps/plugin-dialog";
import { writeTextFile } from "@tauri-apps/plugin-fs";
import {
  isPermissionGranted,
  requestPermission,
  sendNotification,
} from "@tauri-apps/plugin-notification";
import { openPath, revealItemInDir } from "@tauri-apps/plugin-opener";

import type {
  FileDropEvent,
  FileReference,
  NotificationRequest,
  PlatformAdapter,
  PlatformCapabilities,
  SaveFileRequest,
  SelectedSource,
} from "./types";

/**
 * Backs onto the two plugins registered in src-tauri/src/lib.rs
 * (tauri-plugin-dialog, tauri-plugin-opener) and the permissions granted in
 * src-tauri/capabilities/default.json. If a call here starts failing with a
 * permission-denied error, that's the file to check first.
 */
export const tauriPlatform: PlatformAdapter = {
  async selectFolder(): Promise<SelectedSource | null> {
    const selected = await open({ directory: true, multiple: false });
    if (!selected) return null;

    const path = Array.isArray(selected) ? selected[0] : selected;
    const displayName = path.split(/[\\/]/).filter(Boolean).pop() ?? path;
    return { kind: "local-folder", path, displayName };
  },

  async selectFiles(): Promise<SelectedSource[]> {
    const selected = await open({
      multiple: true,
      filters: [
        {
          name: "Documents",
          extensions: ["pdf", "docx", "pptx", "txt", "md", "csv",
            "png", "jpg", "jpeg", "gif", "bmp", "webp", "tiff"],
        },
      ],
    });
    if (!selected) return [];
    const paths = Array.isArray(selected) ? selected : [selected];
    return paths.map((path) => ({
      kind: "local-folder" as const,
      path,
      displayName: path.split(/[\\/]/).filter(Boolean).pop() ?? path,
    }));
  },

  async openFile(reference: FileReference): Promise<void> {
    await openPath(reference.path);
  },

  async revealFile(reference: FileReference): Promise<void> {
    await revealItemInDir(reference.path);
  },

  getAssetUrl(reference: FileReference): string | null {
    // convertFileSrc rewrites a local path to the asset:// origin the
    // webview's CSP already allowlists (tauri.conf.json's img-src) -- this
    // is how a search result's image thumbnail loads without a backend
    // route to serve it.
    return convertFileSrc(reference.path);
  },

  async notify(request: NotificationRequest): Promise<boolean> {
    try {
      // Permission is requested lazily -- on the first notification we actually
      // want to send -- rather than at startup, so the OS prompt arrives with
      // obvious context instead of before the user has done anything.
      let granted = await isPermissionGranted();
      if (!granted) granted = (await requestPermission()) === "granted";
      if (!granted) return false;

      sendNotification({ title: request.title, body: request.body });
      return true;
    } catch {
      // Denied, or the plugin/capability isn't available in this build. The
      // caller's toast already covered the user; nothing to escalate.
      return false;
    }
  },

  async saveFile(request: SaveFileRequest): Promise<boolean> {
    const path = await save({ defaultPath: request.suggestedName });
    if (!path) return false; // user cancelled
    // Picking the path through the dialog plugin is what authorises this
    // write: it adds that exact file to the fs scope, so no broad filesystem
    // permission is needed (see capabilities/default.json).
    await writeTextFile(path, request.contents);
    return true;
  },

  async onFilesDropped(handler: (event: FileDropEvent) => void): Promise<() => void> {
    // Tauri's window intercepts the OS-level drop before the DOM ever sees a
    // native `drop` event (dragDropEnabled defaults to true) -- this is the
    // only way to get the dragged/dropped paths, not a browser dragover/drop
    // listener. "over" is deliberately not forwarded -- see FileDropEvent's
    // docstring.
    return getCurrentWebview().onDragDropEvent((event) => {
      if (event.payload.type === "enter") {
        handler({ type: "enter", paths: event.payload.paths });
      } else if (event.payload.type === "drop") {
        handler({ type: "drop", paths: event.payload.paths });
      } else if (event.payload.type === "leave") {
        handler({ type: "leave" });
      }
    });
  },

  getPlatformCapabilities(): PlatformCapabilities {
    return {
      environment: "tauri",
      canSelectFolder: true,
      canOpenFile: true,
      canRevealFile: true,
      canNotify: true,
      canDropFiles: true,
    };
  },
};
