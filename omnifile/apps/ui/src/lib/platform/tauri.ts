import { convertFileSrc } from "@tauri-apps/api/core";
import { open } from "@tauri-apps/plugin-dialog";
import {
  isPermissionGranted,
  requestPermission,
  sendNotification,
} from "@tauri-apps/plugin-notification";
import { openPath, revealItemInDir } from "@tauri-apps/plugin-opener";

import type {
  FileReference,
  NotificationRequest,
  PlatformAdapter,
  PlatformCapabilities,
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

  getPlatformCapabilities(): PlatformCapabilities {
    return {
      environment: "tauri",
      canSelectFolder: true,
      canOpenFile: true,
      canRevealFile: true,
      canNotify: true,
    };
  },
};
